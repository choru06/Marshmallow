// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import "ThemeCatalog.js" as Catalog
import "motion.js" as Motion
import "ListSync.js" as ListSync
import "DockCandy.js" as DockCandy
import "DockEntries.js" as DockEntries
import "app-icons" as Artwork

DockWindow {
    id: dock
    required property var scene
    readonly property bool bodyVisible: dockBody.visible
    readonly property bool transitionRunning: dockTransition.running
    readonly property int exclusiveHeight: baseHeight - dockShadow.padding
    readonly property bool windowAnchorEnabled: dockMotion.resolved.dockWindowAnchor
    readonly property alias pinnedViewport: pinnedScroll
    readonly property var focusWindow: dockBody.Window.window
    readonly property Item focusedApp: {
        const item = focusWindow ? focusWindow.activeFocusItem : null;
        return item && item.parent === pinnedRow ? item : null;
    }
    readonly property bool inputHeld: bubbleMenu || edgePress.pressed || edgeSwipe.pressed || dockSwipe.pressed
        || dockPress.active || dockApps.down || dockHome.down || dockWindows.down || dockOverflow.down || dockControls.down
        || (scene.dockKeyboard && (focusedApp || dockApps.visualFocus || dockHome.visualFocus || dockWindows.visualFocus || dockOverflow.visualFocus || dockControls.visualFocus))
        || (!scene.dockTouch && (edgeHover.hovered || dockHover.hovered))
    function focusApps() { dockApps.forceActiveFocus(Qt.TabFocusReason); }
    function cancelGestures() {
        if (edgeSwipe) edgeSwipe.cancel();
        if (dockSwipe) dockSwipe.cancel();
    }
    function buttonGeometry(origin) {
        const button = origin === "dock-apps" ? dockApps : dockWindows;
        const a = button.mapToItem(dockBody.parent, 0, 0);
        const b = button.mapToItem(dockBody.parent, button.width, button.height);
        const output = scene.targetScreen;
        return {rect: Qt.rect((output.width - width) / 2 + a.x, output.height - height + a.y,
                              b.x - a.x, b.y - a.y), corner: button.curve};
    }
    objectName: "dock"
    property bool snappingMotion: false
    MotionStyle {
        id: dockMotion
        objectName: "dockMotion"
        theme: scene.theme
        channel: "dock"
        onSignatureChanged: {
            if (!bubble) return;
            dock.snappingMotion = true;
            if (dockSwipe) dockSwipe.cancel();
            if (edgeSwipe) edgeSwipe.cancel();
            if (edgeDwell) edgeDwell.stop();
            dockReboundMotion.stop();
            dock.settleIconOrder();
            dock.restingSwipeOffset = 0;
            dock.swipeStartOffset = 0;
            dock.snappingMotion = false;
        }
    }
    readonly property int contentInset: 8
    readonly property int buttonSize: scene.targetScreen.width < 600 ? 48 : 56
    readonly property real gloss: typeof scene.theme.glossStrength === "number"
        ? Math.max(0, Math.min(100, scene.theme.glossStrength)) / 100 : 0.6
    readonly property int baseHeight: dockRow.implicitHeight + 2 * (contentInset + dockShadow.padding)
    // A small label above a dock icon. A long press turns it into a menu for that app.
    property string bubbleText: ""
    property var bubbleRow: null
    property Item bubbleItem: null
    property bool bubbleMenu: false
    property bool bubbleByKey: false
    property bool bubbleAuto: false
    // Opened by a long press or a right click: it stays while it is used.
    property bool bubbleHeld: false
    // The menu choice that had the keyboard, kept across a rebuilt menu.
    property string bubbleFocusKind: ""
    // Ten icons fit; running apps beyond them are counted on "+N".
    readonly property int iconCap: 10
    property int overflowCount: 0
    function menuHasFocus() {
        const window = bubble.Window.window;
        for (let node = window ? window.activeFocusItem : null; node; node = node.parent)
            if (node === bubble) return true;
        return false;
    }
    // A keyboard-opened menu closes once the keyboard leaves it and its icon.
    function followMenuFocus() {
        if (!bubbleMenu || bubbleAuto || !bubbleByKey || menuHasFocus()) return;
        const window = bubble.Window.window;
        const focused = window ? window.activeFocusItem : null;
        if (focused && focused === bubbleItem) return;
        hideBubble();
    }
    // Left and Right walk every dock button in order, wrapping at the ends.
    function dockStops() {
        const stops = [dockApps];
        for (let i = 0; i < pinnedRepeater.count; ++i) {
            const item = pinnedRepeater.itemAt(i);
            if (item) stops.push(item);
        }
        for (const item of [dockOverflow, dockHome, dockWindows, dockControls]) if (item.visible) stops.push(item);
        return stops;
    }
    function moveDockFocus(step) {
        const stops = dockStops();
        const at = stops.findIndex(item => item.activeFocus);
        if (at < 0) return false;
        stops[(at + step + stops.length) % stops.length].forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    function reopenMenu(source, kind, byKey) {
        if (!source || !source.row || !source.row.entry || !source.visible) return;
        bubbleFocusKind = kind;
        showBubble(source.row.entry.name, source, source.row, byKey ? "key" : true);
    }
    readonly property bool previewAvailable: !!scene.taskMonitor
        && typeof scene.taskMonitor.windowCards === "function"
        && typeof scene.taskMonitor.requestWindow === "function"
    readonly property var previewRows: {
        if (!bubbleMenu || !previewAvailable || !bubbleRow || !bubbleRow.running) return [];
        const revision = scene.taskMonitor.windowRevision;
        return scene.taskMonitor.windowCards(bubbleRow.running, scene.outputRect);
    }
    ListModel { id: windowCardRows }
    function syncPreview() {
        const keys = [];
        const values = Object.create(null);
        for (const row of previewRows) {
            keys.push(row.key);
            values[row.key] = {windowTitle: row.title, minimized: row.minimized, captureAllowed: row.captureAllowed === true};
        }
        ListSync.syncKeyed(windowCardRows, "windowKey", keys, values);
    }
    onPreviewRowsChanged: syncPreview()
    readonly property bool bubbleShown: bubbleText !== "" && scene.dockShown
    // The bubble's visual lifetime is independent of its logical content:
    // hideBubble clears window identities immediately, including capture.
    MotionTransition {
        id: bubblePose
        objectName: "dockBubbleTransition"
        visible: false
        style: dockMotion
        presentationActive: dock.bubbleShown
        animateOnCompleted: false
        entryX: 0
        entryY: dockMotion.spatial ? Math.min(10, dockMotion.travel) : 0
        entryScale: dockMotion.spatial ? Math.max(0.9, Math.min(0.97, dockMotion.entryScale)) : 1
        onPresentationActiveChanged: if (presentationActive && initialized) replayContinuous()
    }
    onBubbleMenuChanged: if (bubbleShown && bubblePose && bubblePose.initialized) bubblePose.replayContinuous()
    function showBubble(text, item, row, menu) {
        bubbleRest.stop();
        previewDwell.stop();
        previewLeave.stop();
        bubbleText = text;
        bubbleItem = item;
        bubbleRow = row;
        bubbleByKey = menu === "key";
        bubbleHeld = menu === true;
        bubbleAuto = false;
        bubbleMenu = (menu === true || menu === "key") && row !== null;
        if (bubbleMenu) bubbleRest.restart();
        else if (previewAvailable && row && row.running && item.hovered
                 && Number(scene.runningCounts[row.running]) >= 2)
            previewDwell.restart();
    }
    function hideBubble() {
        bubbleRest.stop();
        previewDwell.stop();
        previewLeave.stop();
        bubbleText = "";
        bubbleRow = null;
        bubbleItem = null;
        bubbleMenu = false;
        bubbleByKey = false;
        bubbleHeld = false;
        bubbleAuto = false;
        bubbleFocusKind = "";
    }
    function leaveBubble(item) {
        if (bubbleItem !== item) return;
        previewDwell.stop();
        if (bubbleAuto) previewLeave.restart();
        else if (!bubbleMenu) hideBubble();
    }
    function restoreBubbleFocus() {
        const from = bubbleItem;
        hideBubble();
        if (from) from.forceActiveFocus(Qt.BacktabFocusReason);
    }
    function windowAction(key, close) {
        const row = bubbleRow;
        if (!row || !row.running || !previewAvailable
                || !scene.taskMonitor.requestWindow(row.running, key, close)) {
            scene.showNotice("해당 창이 이미 닫혔거나 사용할 수 없습니다.");
            return;
        }
        if (!close) {
            hideBubble();
            scene.dismissDock();
        }
    }
    Timer {
        id: previewDwell
        interval: 360
        onTriggered: {
            if (!dock.bubbleItem || !dock.bubbleItem.hovered || !dock.bubbleRow
                    || !dock.previewAvailable || Number(scene.runningCounts[dock.bubbleRow.running]) < 2)
                return;
            dock.bubbleAuto = true;
            dock.bubbleMenu = true;
            if (!dock.previewRows.length) dock.hideBubble();
        }
    }
    Timer {
        id: previewLeave
        interval: 160
        onTriggered: if (dock.bubbleAuto && !bubbleHover.hovered
            && (!dock.bubbleItem || !dock.bubbleItem.hovered)) dock.hideBubble()
    }
    // Dock icons are rows keyed by app. A window opening or closing, or a
    // settings save, updates only the rows it changes, so the other icons
    // keep their press, keyboard focus and long-press menu.
    ListModel { id: pinnedRows }
    readonly property var entryByKey: Object.create(null)
    property int entryVersion: 0
    property bool pinnedReady: false
    readonly property bool canPresentIconOrder: scene.dockShown && dockMotion.spatial
        && !!pinnedScroll && !pinnedScroll.moving
    readonly property bool canReorderIcons: canPresentIconOrder && pinnedScroll.interactionLocks === 0
    onCanPresentIconOrderChanged: if (!canPresentIconOrder) settleIconOrder()
    onCanReorderIconsChanged: {
        if (!canPresentIconOrder || !pinnedRepeater) return;
        // A press must not move its own hit target. Hold the real
        // delegate at its current pose until the pointer releases it.
        for (let i = 0; i < pinnedRepeater.count; ++i) {
            const icon = pinnedRepeater.itemAt(i);
            if (!icon) continue;
            if (!canReorderIcons) icon.freezeOrder();
            else icon.resumeOrder();
        }
    }
    function settleIconOrder() {
        if (!pinnedRepeater) return;
        for (let i = 0; i < pinnedRepeater.count; ++i) {
            const icon = pinnedRepeater.itemAt(i);
            if (icon) icon.settleOrder();
        }
    }
    function snapshotIconOrder() {
        const poses = Object.create(null);
        if (!pinnedRepeater || !canReorderIcons || !pinnedReady) return poses;
        for (let i = 0; i < pinnedRepeater.count; ++i) {
            const icon = pinnedRepeater.itemAt(i);
            if (icon) poses[icon.appKey] = {paintX: icon.x + icon.orderOffset,
                targetX: icon.x, velocity: icon.orderVelocity()};
        }
        return poses;
    }
    function rowFor(key, running, pinnedApp, version) {
        return {entry: entryByKey[key] || null, pinned: pinnedApp === true, running: running || ""};
    }
    function syncPinned() {
        const keys = [];
        const accepted = new Set();
        const values = Object.create(null);
        const oldKeys = [];
        const versions = new Map();
        for (let i = 0; i < pinnedRows.count; ++i) {
            const row = pinnedRows.get(i);
            oldKeys.push(row.appKey);
            versions.set(row.appKey, row.entryVersion);
        }
        let overflow = 0;
        for (const row of scene.pinnedEntries) {
            const key = String(row.entry.id);
            if (accepted.has(key)) continue;
            if (row.pinned !== true && keys.length >= iconCap) {
                overflow += 1;
                continue;
            }
            // A changed entry (an app lab override) gets a new version, so
            // its row re-reads it without being rebuilt.
            if (entryByKey[key] !== row.entry) {
                entryByKey[key] = row.entry;
                entryVersion += 1;
                values[key] = {entryVersion: entryVersion};
            }
            keys.push(key);
            accepted.add(key);
            values[key] = Object.assign({entryVersion: versions.get(key) || 0}, values[key] || {},
                                        {running: row.running || "", isPinned: row.pinned === true});
        }
        const changed = oldKeys.length !== keys.length || oldKeys.some((key, i) => key !== keys[i]);
        const poses = changed ? snapshotIconOrder() : null;
        ListSync.syncKeyed(pinnedRows, "appKey", keys, values);
        if (poses && canReorderIcons) {
            for (let i = 0; i < pinnedRepeater.count; ++i) {
                const icon = pinnedRepeater.itemAt(i);
                if (icon && poses[icon.appKey]) icon.retargetOrder(poses[icon.appKey]);
            }
        } else if (changed) settleIconOrder();
        pinnedReady = true;
        overflowCount = overflow;
        for (const key of Object.keys(entryByKey)) if (!accepted.has(key)) delete entryByKey[key];
        if (bubbleRow && bubbleRow.entry) {
            const key = String(bubbleRow.entry.id);
            if (values[key]) bubbleRow = rowFor(key, values[key].running, values[key].isPinned);
            else hideBubble();
        }
    }
    Connections {
        target: dock.scene
        function onPinnedEntriesChanged() { dock.syncPinned(); }
    }
    Component.onCompleted: { syncPinned(); syncPreview(); }
    // A label rests after a moment. A menu opened by the keyboard, or one
    // holding the keyboard, stays until Esc or the focus leaves it; a long
    // press keeps it for a generous while, since a tap elsewhere goes to the app.
    Timer {
        id: bubbleRest
        objectName: "dockBubbleRest"
        interval: dock.bubbleHeld ? 30000 : 5000
        onTriggered: {
            if (bubbleHover.hovered || (dock.bubbleMenu && !dock.bubbleAuto && (dock.bubbleByKey || dock.menuHasFocus())))
                return;
            dock.hideBubble();
        }
    }
    Connections {
        target: dockBody.Window.window
        ignoreUnknownSignals: true
        function onActiveFocusItemChanged() { Qt.callLater(dock.followMenuFocus); }
    }
    Connections {
        target: scene
        function onDockShownChanged() { if (!scene.dockShown) dock.hideBubble(); }
    }
    MotionTransition {
        id: dockTransition
        objectName: "dockMotionTransition"
        style: dockMotion
        entryX: 0
        exitX: 0
        entryY: dockMotion.spatial ? dock.baseHeight : 0
        exitY: dockMotion.spatial ? dock.baseHeight : 0
        entryScale: dockMotion.spatial ? Math.max(0.94, Math.min(0.96, dockMotion.entryScale)) : 1
        exitScale: dockMotion.spatial ? Math.max(0.94, Math.min(0.96, dockMotion.exitScale)) : 1
        shown: scene.dockShown
        tracking: edgeSwipe.active
        // The dock rises with the finger: one dock height of travel is a full reveal.
        readonly property real pullTravel: Math.max(64, dock.baseHeight)
        readonly property var pullResponse: Motion.pullResponse(dockMotion, -edgeSwipe.translation, pullTravel, 24)
        function follow() { Motion.followEdgePull(dockTransition); }
        trackProgress: pullResponse.offset / pullTravel
        trackVelocity: -edgeSwipe.visualVelocity * pullResponse.gain / pullTravel
        measurePaintVelocity: dockShadow.gpuTrailAvailable
    }
    readonly property real reveal: dockTransition.reveal
    readonly property real fadeAmount: dockTransition.fadeAmount
    property real restingSwipeOffset: 0
    property real swipeStartOffset: 0
    readonly property var swipeResponse: dockMotion.boundedDragResponse(dockSwipe.translation,
        dockSwipe.effectiveCommitDistance, swipeStartOffset, Math.min(-88, swipeStartOffset), Math.max(64, swipeStartOffset))
    function liveSwipeOffset() { return swipeResponse.offset; }
    readonly property real targetSwipeOffset: dockMotion.spatial && scene.dockShown && dockSwipe.active ? liveSwipeOffset() : 0
    readonly property real swipeOffset: !dockMotion.spatial ? 0 : dockSwipe.active ? liveSwipeOffset() : restingSwipeOffset
    function returnDockDrag(velocity) {
        if (dockReboundMotion.running) return;
        if (!dockMotion.spatial) restingSwipeOffset = 0;
        else {
            const v = velocity || 0;
            dockReboundMotion.start([dockMotion.boundedGesturePlan(restingSwipeOffset, 0, v, "settle",
                Math.min(-88, restingSwipeOffset), Math.max(64, restingSwipeOffset))]);
        }
    }
    KineticDriver {
        id: dockReboundMotion
        onSampled: values => dock.restingSwipeOffset = values[0]
    }
    output: scene.targetScreen
    bodyItem: dockBody
    bubbleItemForMask: bubble
    edgeItem: edgeArea
    menuVisible: dock.bubbleShown && dock.bubbleMenu
    shown: scene.dockShown
    blurEnabled: scene.dockBlurAvailable
    keyboardGranted: scene.dockKeyboardGrant
    keyboardRequested: scene.dockKeyboard
    implicitWidth: Math.min(scene.targetScreen.width, dockRow.implicitWidth + 2 * (contentInset + dockShadow.padding))
    // Reserve drag headroom before the press, keeping native scene coordinates
    // stable while the dock follows a finger. Transparent space passes through.
    implicitHeight: baseHeight + Math.max(96, bubbleShown ? bubble.height + 12 : 0)
    MaterialSurface {
        id: dockBody
        objectName: "dockBody"
        theme: scene.theme
        surfaceRole: "dock"
        x: dockShadow.padding + dockTransition.poseX
        y: parent.height - dock.baseHeight + dockShadow.padding + dockTransition.poseY + dock.swipeOffset
            + (scene.startupReveal ? scene.startupReveal.dockY : 0)
        width: parent.width - 2 * dockShadow.padding
        height: dock.baseHeight - 2 * dockShadow.padding
        radius: Math.min(Catalog.roleRadius(scene.theme,"dock", typeof scene.theme.surfaceRoundness === "number" ? scene.theme.surfaceRoundness : Math.max(0,height / 2 - 8)) + 8, width / 2, height / 2)
        antialiasing: radius > 0
        color: scene.dockColor
        glassEdge: scene.dockBlurAvailable
        border.width: scene.theme.highContrast === true ? 2 : 1
        border.color: scene.theme.highContrast === true ? scene.theme.ink : Qt.rgba(1, 1, 1, 0.10)
        glassStrength: dockMotion.resolved.surfaceGlass
        nativeBackdropBlur: scene.dockBlurAvailable
        visible: scene.dockShown || edgeSwipe.active || dockTransition.running
        enabled: scene.dockShown
        opacity: (dockMotion.spatial ? 1 : dockMotion.fade ? Math.max(0, Math.min(1, dock.fadeAmount)) : 1) * (scene.startupReveal ? scene.startupReveal.dock : 1)
        transformOrigin: Item.Bottom
        scale: (dockMotion.spatial ? Math.min(1.04, dockTransition.poseScale) : 1)
            * (scene.startupReveal ? scene.startupReveal.dockScale : 1)
        Rectangle {
            anchors.top: parent.top
            anchors.topMargin: 1
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: dockBody.radius
            anchors.rightMargin: dockBody.radius
            height: 1
            color: Qt.rgba(1, 1, 1, scene.theme.isDark ? 0.16 : 0.64)
            visible: scene.theme.highContrast !== true && scene.theme.reduceTransparency !== true
            Accessible.ignored: true
        }
        // Brief reflected light at the moving edge. Use the existing bounded
        // reveal; no new animation, raster, input region or layout geometry.
        Rectangle {
            objectName: "dockArrivalRim"
            anchors.fill: parent
            anchors.margins: 1
            radius: Math.max(0, dockBody.radius - 1)
            color: "transparent"
            border.width: 1
            border.color: scene.theme.isDark ? scene.theme.ink : scene.theme.paper
            antialiasing: true
            enabled: false
            Accessible.ignored: true
            readonly property real progress: Math.max(0, Math.min(1, dock.reveal))
            opacity: 0.48 * dock.gloss * 4 * progress * (1 - progress) * dockBody.color.a
            visible: dockMotion.spatial && dockBody.width >= 4 && dockBody.height >= 4
                && scene.theme.highContrast !== true
                && (scene.theme.effectiveGraphicsQuality || scene.theme.graphicsQuality) !== "simple"
                && opacity > 0.005
        }
        HoverHandler {
            id: dockHover
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            onHoveredChanged: if (hovered) {
                scene.dockTouch = false;
                if (!scene.dockKeyboardGrant) scene.dockKeyboard = false;
            }
        }
        PointHandler {
            id: dockPress
            onActiveChanged: if (active) {
                scene.dockKeyboard = false;
                scene.dockKeyboardGrant = false;
                scene.dockTouch = point.device.type === PointerDevice.TouchScreen;
            }
        }
        Keys.onEscapePressed: {
            if (dock.bubbleMenu && !dock.bubbleAuto) dock.restoreBubbleFocus();
            else scene.dismissDock();
        }
        Keys.onPressed: event => {
            if ((event.key === Qt.Key_Left || event.key === Qt.Key_Right)
                    && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier
                    && dock.moveDockFocus(event.key === Qt.Key_Right ? 1 : -1))
                event.accepted = true;
        }
        // Commit on release; pulling back or losing the grab cancels safely.
        SwipeGesture {
            id: dockSwipe
            objectName: "dockSwipe"
            visualSmoothing: dockMotion.resolved.gestureVelocitySmoothing
            distanceSensitivity: dockMotion.resolved.gestureDistanceSensitivity
            flickSensitivity: dockMotion.resolved.gestureFlickSensitivity
            deviceFactors: dockMotion.resolved.gestureDeviceFactors
            holdDuration: dockMotion.resolved.gestureHoldDuration
            anchors.fill: parent
            z: 1
            enabled: scene.gesturesEnabled && scene.dockShown && !dock.bubbleMenu
            axis: Qt.Vertical
            direction: scene.dockAutomatic ? 0 : -1
            // A downward pull must finish before the finger leaves the display.
            commitDistance: 64
            positiveCommitDistance: 40
            minimumFlickDistance: 28
            onPressedChanged: {
                if (pressed) {
                    dockReboundMotion.stop();
                    dock.swipeStartOffset = dock.restingSwipeOffset;
                } else Qt.callLater(() => {
                    if (!dockSwipe.pressed && !dockSwipe.active) dock.returnDockDrag(0);
                });
            }
            onActiveChanged: if (!active) dock.restingSwipeOffset = dock.liveSwipeOffset()
            onCanceled: dock.returnDockDrag(dockMotion.boundaryVelocity(dock.swipeResponse, visualVelocity))
            onCommitted: direction => {
                dock.returnDockDrag(dockMotion.boundaryVelocity(dock.swipeResponse, visualVelocity));
                const action = Motion.dockSwipeAction(dockMotion.resolved, direction);
                if (action === "dismiss") scene.dismissDock();
                else if (Motion.workspaceShortcut(action)) {
                    if (!scene.switchWorkspace(action))
                        scene.showNotice("현재 작업 공간 전환을 사용할 수 없습니다.");
                } else if (action !== "none") scene.openPage(action);
            }
        }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 2
            readonly property real feedback: dockSwipe.active ? dockSwipe.progress
                : dockMotion.spatial ? Math.min(1, Math.abs(dock.restingSwipeOffset) / 64) : 0
            width: dockMotion.spatial ? 36 + 28 * feedback : 36
            height: 3
            radius: 1.5
            color: scene.theme.berry
            opacity: dockSwipe.active ? 1 : feedback
            visible: dockSwipe.active || feedback > 0.01
        }
        SurfaceShadow {
            id: dockShadow
            objectName: "dockGestureShadow"
            theme: scene.theme
            dark: scene.theme.isDark
            cornerRadius: dockBody.radius
            strength: (typeof scene.theme.shadowStrength === "number" ? scene.theme.shadowStrength / 100 : 1) * 0.55
            paddingDepth: dockMotion.spatial && dockMotion.resolved.gestureElevation > 0 ? 1.35 : 1
            depth: Motion.gestureShadowDepth(dock.swipeOffset, 64, dockMotion.resolved.gestureElevation, dockMotion.spatial)
            motionBlurStrength: dockMotion.resolved.surfaceMotionBlur
            velocityX: gpuTrailAvailable ? dockTransition.paintVelocity[0] : 0
            velocityY: gpuTrailAvailable ? dockTransition.paintVelocity[1] + (dockSwipe.active
                ? dockMotion.boundaryVelocity(dock.swipeResponse,dockSwipe.visualVelocity)
                : dockReboundMotion.running ? dockReboundMotion.velocities[0] || 0 : 0) : 0
        }
        RowLayout {
            id: dockRow
            objectName: "dockRow"
            anchors.fill: parent
            anchors.margins: dock.contentInset
            spacing: 4
            TouchButton {
                id: dockApps
                objectName: "dockApps"
                theme: scene.theme
                onHoveredChanged: hovered ? dock.showBubble(label, dockApps, null, false) : dock.leaveBubble(dockApps)
                onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockApps, null, false) : dock.leaveBubble(dockApps)
                Layout.preferredWidth: dock.buttonSize
                Layout.preferredHeight: dock.buttonSize
                curve: dock.buttonSize / 2
                iconSize: 24
                symbol: "view-grid"
                label: "앱 보관함"
                plain: true
                onClicked: scene.openPage("apps", "dock-apps")
            }
            Rectangle {
                visible: scene.pinnedEntries.length > 0
                Layout.preferredWidth: 1
                Layout.preferredHeight: 28
                Layout.leftMargin: 8
                Layout.rightMargin: 8
                color: scene.theme.tint
            }
            Flickable {
                id: pinnedScroll
                objectName: "pinnedScroll"
                visible: scene.pinnedEntries.length > 0
                Layout.fillWidth: true
                Layout.minimumWidth: visible ? dock.buttonSize : 0
                Layout.preferredWidth: pinnedRow.implicitWidth
                Layout.preferredHeight: dock.buttonSize
                contentWidth: pinnedRow.implicitWidth
                contentHeight: height
                clip: true
                function revealButton(button) {
                    if (!button || !button.visualFocus) return;
                    const left = button.x + button.orderOffset;
                    contentX = Math.max(0, Math.min(contentWidth - width,
                        Math.max(left + button.width - width, Math.min(contentX, left))));
                }
                onWidthChanged: revealButton(dock.focusedApp)
                onContentWidthChanged: revealButton(dock.focusedApp)
                // A finger resting on an icon keeps the row still, so the icon
                // can follow it (see PointerPull). The row is all icons, so a
                // drag that starts at once still scrolls it.
                readonly property int interactionLocks: pinnedHold.count
                readonly property bool holdLocked: pinnedHold.locked
                function acquireScrollLock(immediate) { return pinnedHold.acquire(immediate); }
                function releaseScrollLock(token) { pinnedHold.release(token); }
                ScrollContactLock {
                    id: pinnedHold
                    presentationActive: pinnedScroll.visible && pinnedScroll.enabled && !!pinnedScroll.Window.window
                        && pinnedScroll.Window.visibility !== Window.Hidden && pinnedScroll.Window.visibility !== Window.Minimized
                    dragging: pinnedScroll.dragging
                    onLockStarted: pinnedScroll.cancelFlick()
                }
                interactive: contentWidth > width && !holdLocked
                flickableDirection: Flickable.HorizontalFlick
                boundsBehavior: Flickable.StopAtBounds
                onMovementStarted: dock.hideBubble()
                QQC.ScrollIndicator.horizontal: QQC.ScrollIndicator {}
                Item {
                    id: pinnedRow
                    objectName: "pinnedRow"
                    height: pinnedScroll.height
                    width: implicitWidth
                    readonly property int spacing: 4
                    implicitWidth: pinnedRows.count > 0
                        ? pinnedRows.count * dock.buttonSize + (pinnedRows.count - 1) * spacing : 0
                    onWidthChanged: if (!dock.canReorderIcons) dock.settleIconOrder()
                    Connections {
                        target: dock
                        function onButtonSizeChanged() { dock.settleIconOrder(); }
                    }
                    Repeater {
                        id: pinnedRepeater
                        model: pinnedRows
                        QQC.Button {
                            id: pinned
                            objectName: "pinned-" + row.entry.id
                            required property string appKey
                            required property string running
                            required property bool isPinned
                            required property int entryVersion
                            required property int index
                            readonly property var row: dock.rowFor(appKey, running, isPinned, entryVersion)
                            // Open windows: none, one (a capsule) or several (two beads).
                            readonly property int windowCount: row.running === "" ? 0
                                : Math.max(1, Number(scene.runningCounts[row.running]) || 1)
                            // The app in front wears a tinted plate and a longer bar.
                            readonly property bool frontApp: row.running !== "" && scene.rowIsApp(row, scene.activeAppId)
                            // Another app's window is asking to be looked at.
                            readonly property bool wantsAttention: !frontApp && row.running !== ""
                                && scene.attentionIds.some(id => scene.rowIsApp(row, id))
                            readonly property bool launchPending: !!scene.pendingLaunchAnchor
                                && scene.pendingLaunchAnchor.desktopId === row.entry.id
                            // Feedback belongs to the launch request, not its optional motion anchor.
                            readonly property bool requestPending: !!scene.pendingLaunch
                                && scene.pendingLaunch.desktopId === String(row.entry.id)
                            readonly property var markerPose: DockCandy.marker(windowCount, frontApp, requestPending)
                            readonly property real indicatorWidth: markerPose.width
                            readonly property bool entering: iconArrival.running
                            MotionTransition {
                                id: iconArrival
                                objectName: "dockIconEntry-" + pinned.appKey
                                visible: false
                                style: dockMotion
                                presentationActive: scene.dockShown
                                animateOnCompleted: dock.pinnedReady && scene.dockShown
                                entryX: 0
                                entryY: dockMotion.spatial ? Math.min(6, dockMotion.travel) : 0
                                entryScale: dockMotion.spatial ? 0.94 : 1
                            }
                            x: index * (dock.buttonSize + pinnedRow.spacing)
                            width: dock.buttonSize
                            height: dock.buttonSize
                            property real orderOffset: 0
                            readonly property bool reordering: orderDriver.running
                            // The real button moves, so focus, hit testing and
                            // window launch anchors follow the same paint.
                            transform: Translate { x: pinned.orderOffset }
                            z: activeFocus || down ? 2 : reordering ? 1 : 0
                            function orderVelocity() { return orderDriver.currentVelocities()[0] || 0; }
                            function freezeOrder() { if (orderDriver) orderDriver.stop(); }
                            function resumeOrder() {
                                if (orderDriver && !orderDriver.running && Math.abs(orderOffset) >= 0.01)
                                    retargetOrder({paintX: x + orderOffset, targetX: NaN, velocity: 0});
                            }
                            function settleOrder() {
                                freezeOrder();
                                orderOffset = 0;
                            }
                            function retargetOrder(old) {
                                const lower = -x;
                                const upper = Math.max(0, pinnedRow.width - width) - x;
                                if (Math.abs(old.targetX - x) < 0.01
                                        && old.paintX >= 0 && old.paintX + width <= pinnedRow.width + 0.01) return;
                                const delta = Math.max(lower, Math.min(upper, old.paintX - x));
                                if (!dock.canReorderIcons || Math.abs(delta) < 0.01) { settleOrder(); return; }
                                const velocity = Math.abs(delta - (old.paintX - x)) < 0.01
                                    ? Motion.boundedPoseVelocity(delta, old.velocity, lower, upper) : 0;
                                const time = dockMotion.duration("settle");
                                if (time <= 0) { settleOrder(); return; }
                                const recipe = Object.assign({}, dockMotion.resolved, {gestureMomentum: 1});
                                orderDriver.start([Motion.limitKineticPlan(
                                    Motion.kineticPlan(Motion.axisRecipe(recipe, "x"), delta, 0, velocity, time, "settle"),
                                    lower, upper, 1)]);
                            }
                            KineticDriver {
                                id: orderDriver
                                onSampled: values => pinned.orderOffset = values[0]
                            }
                            padding: 0
                            // Leave the outer 3px for PressSurface's keyboard ring inside the clip.
                            // Insets affect the face only; the entire slot remains interactive.
                            topInset: 3
                            bottomInset: topInset
                            leftInset: topInset
                            rightInset: topInset
                            focusPolicy: Qt.StrongFocus
                            hoverEnabled: true
                            Accessible.name: row.entry.name + (windowCount >= 2 ? ", 창 " + windowCount + "개 열림"
                                                               : row.running ? ", 실행 중" : requestPending ? ", 실행 요청 중" : "")
                                             + (frontApp ? ", 사용 중" : wantsAttention ? ", 확인 필요" : "")
                            function activateFromKey(event) {
                                event.accepted = true;
                                if (event.isAutoRepeat) return;
                                dock.hideBubble();
                                scene.launchPinned(row, pinned);
                            }
                            Keys.onReturnPressed: event => activateFromKey(event)
                            Keys.onEnterPressed: event => activateFromKey(event)
                            Keys.onMenuPressed: dock.showBubble(row.entry.name, pinned, row, "key")
                            // Shift+F10 is the menu key on keyboards without one.
                            Keys.onPressed: event => {
                                if (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier)) {
                                    dock.showBubble(row.entry.name, pinned, row, "key");
                                    event.accepted = true;
                                }
                            }
                            onClicked: {
                                if (dock.bubbleMenu && !dock.bubbleAuto) dock.hideBubble();
                                else { dock.hideBubble(); scene.launchPinned(row, pinned); }
                            }
                            onPressAndHold: dock.showBubble(row.entry.name, pinned, row, true)
                            // A mouse's right button opens the same menu as a long
                            // press; its middle button always starts a new window.
                            TapHandler {
                                acceptedButtons: Qt.RightButton | Qt.MiddleButton
                                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                onTapped: (point, button) => {
                                    if (button === Qt.MiddleButton) {
                                        dock.hideBubble();
                                        scene.launchNewWindow(pinned.row.entry);
                                    } else dock.showBubble(pinned.row.entry.name, pinned, pinned.row, true);
                                }
                            }
                            onHoveredChanged: hovered ? dock.showBubble(row.entry.name, pinned, row, false) : dock.leaveBubble(pinned)
                            onVisualFocusChanged: {
                                if (visualFocus) {
                                    pinnedScroll.revealButton(pinned);
                                    dock.showBubble(row.entry.name, pinned, row, false);
                                } else dock.leaveBubble(pinned);
                            }
                            background: PressSurface {
                                id: pinnedFace
                                theme: scene.theme
                                pressed: pinned.down
                                hovered: pinned.hovered
                                selected: pinned.frontApp
                                keyboardFocus: pinned.visualFocus
                                baseColor: "transparent"
                                curve: Math.max(0, dockBody.radius - dock.contentInset - pinned.topInset)
                            }
                            contentItem: Item {
                                // Entry affects only paint; the 48/56px
                                // button and its launch anchor stay fixed.
                                scale: dockMotion.spatial ? Math.min(1, Math.max(0.9, iconArrival.poseScale)) : 1
                                opacity: dockMotion.fade ? iconArrival.fadeAmount : 1
                                transform: Translate {
                                    x: pinnedFace.contentOffsetX
                                    y: pinnedFace.contentOffset + (dockMotion.spatial
                                        ? Math.max(0, Math.min(3, iconArrival.poseY)) : 0)
                                }
                                Image {
                                    id: pinnedImage
                                    objectName: "pinnedImage-" + pinned.row.entry.id
                                    property bool snappingMotion: false
                                    property real pressScale: pinned.down ? dockMotion.pressedScale : 1
                                    anchors.centerIn: parent
                                    // One baseline for every icon, including apps without windows.
                                    // Reserve a separate strip below for the candy and its clearance.
                                    anchors.verticalCenterOffset: -3
                                    width: pinned.width - 16
                                    height: width
                                    sourceSize: Qt.size(64, 64)
                                    fillMode: Image.PreserveAspectFit
                                    source: Artwork.AppIcons.source(pinned.row.entry, "", "application-x-executable")
                                    // The existing surface hover channel gently lifts the original app icon.
                                    // No extra timer, pointer handler, or moving hit area.
                                    readonly property var hoverPose: DockCandy.hoverPose(
                                        dockMotion.spatial && scene.dockShown && !pinned.down && !pinnedFace.pullActive
                                            && pinnedFace.responseMode !== "lift" ? pinnedFace.responseHover : 0,
                                        pinned.width, pinned.height + 2 * anchors.verticalCenterOffset, width)
                                    scale: pressScale * hoverPose.scale
                                    transform: Translate { y: -pinnedImage.hoverPose.lift }
                                    Behavior on pressScale {
                                        id: pinnedPressBehavior
                                        enabled: dockMotion.spatial && !pinnedImage.snappingMotion
                                        NumberAnimation {
                                            id: pinnedPressMotion
                                            duration: dockMotion.duration(pinnedPressBehavior.targetValue < 1 ? "press" : "release")
                                            easing.type: dockMotion.easing(pinnedPressBehavior.targetValue < 1 ? "press" : "release")
                                            easing.bezierCurve: dockMotion.bezierCurve(pinnedPressBehavior.targetValue < 1 ? "press" : "release")
                                            easing.overshoot: dockMotion.overshoot
                                        }
                                    }
                                    Connections {
                                        target: dockMotion
                                        function onSignatureChanged() {
                                            pinnedImage.snappingMotion = true;
                                            pinnedImage.pressScale = Qt.binding(() => pinned.down ? dockMotion.pressedScale : 1);
                                            pinnedImage.snappingMotion = false;
                                        }
                                    }
                                }
                                Rectangle {
                                    id: runningIndicator
                                    property bool snappingMotion: false
                                    objectName: "runningIndicator-" + pinned.row.entry.id
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    anchors.horizontalCenterOffset: splitPose.primary
                                    anchors.alignWhenCentered: false
                                    // Separate the bead spatially; paint geometry never changes the hit target.
                                    property real splitProgress: pinned.markerPose.multi ? 1 : 0
                                    readonly property var splitPose: DockCandy.splitPose(width, splitProgress)
                                    Behavior on splitProgress {
                                        enabled: dockMotion.spatial && scene.dockShown && !runningIndicator.snappingMotion
                                        NumberAnimation {
                                            duration: dockMotion.duration("settle")
                                            easing.type: Easing.OutCubic
                                        }
                                    }
                                    anchors.bottom: parent.bottom
                                    anchors.bottomMargin: 5
                                    opacity: pinned.markerPose.opacity
                                    width: pinned.indicatorWidth
                                    Behavior on width {
                                        enabled: dockMotion.spatial && scene.dockShown && !runningIndicator.snappingMotion
                                        NumberAnimation { duration: dockMotion.duration("settle"); easing.type: dockMotion.easing("settle"); easing.bezierCurve: dockMotion.bezierCurve("settle"); easing.overshoot: dockMotion.overshoot }
                                    }
                                    Behavior on opacity {
                                        enabled: dockMotion.fade && !runningIndicator.snappingMotion && scene.dockShown
                                        NumberAnimation { duration: dockMotion.duration("fade") }
                                    }
                                    height: pinned.frontApp || pinned.markerPose.outline || scene.theme.highContrast ? 4 : 3
                                    radius: height / 2
                                    color: pinned.markerPose.outline ? "transparent" : pinned.frontApp ? scene.theme.berry
                                        : scene.theme.highContrast ? scene.theme.ink : scene.theme.secondary
                                    border.width: pinned.markerPose.outline ? 1 : 0
                                    border.color: scene.theme.berry
                                    antialiasing: true
                                    // A single reflection on the foreground candy tracks the existing split.
                                    Rectangle {
                                        anchors.left: parent.left
                                        anchors.leftMargin: 3
                                        y: 1
                                        width: Math.max(0, Math.round((parent.width - 6) / 2))
                                        height: 1
                                        color: scene.theme.isDark ? scene.theme.ink : scene.theme.paper
                                        opacity: 0.7 * dock.gloss
                                        visible: pinned.frontApp && pinnedFace.decorativeFeedbackAllowed && opacity > 0
                                        Accessible.ignored: true
                                    }
                                    function settleMarker() {
                                        runningIndicator.snappingMotion = true;
                                        runningIndicator.width = Qt.binding(() => pinned.indicatorWidth);
                                        runningIndicator.splitProgress = Qt.binding(() => pinned.markerPose.multi ? 1 : 0);
                                        runningIndicator.opacity = Qt.binding(() => pinned.markerPose.opacity);
                                        runningIndicator.snappingMotion = false;
                                        secondWindowDot.snappingMotion = true;
                                        secondWindowDot.opacity = Qt.binding(() => secondWindowDot.targetOpacity());
                                        secondWindowDot.snappingMotion = false;
                                    }
                                    Connections {
                                        target: dockMotion
                                        function onSignatureChanged() { runningIndicator.settleMarker(); }
                                    }
                                    Connections {
                                        target: scene
                                        function onDockShownChanged() { if (!scene.dockShown) runningIndicator.settleMarker(); }
                                    }
                                }
                                Rectangle {
                                    objectName: "attentionDot-" + pinned.row.entry.id
                                    anchors.right: pinnedImage.right
                                    anchors.top: pinnedImage.top
                                    anchors.margins: -2
                                    width: 14
                                    height: 14
                                    radius: 7
                                    color: scene.theme.berry
                                    border.width: 2
                                    border.color: scene.theme.paper
                                    visible: pinned.wantsAttention
                                }
                                Rectangle {
                                    id: secondWindowDot
                                    objectName: "secondWindowDot-" + pinned.row.entry.id
                                    property bool snappingMotion: false
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    anchors.horizontalCenterOffset: dockMotion.spatial
                                        ? runningIndicator.splitPose.secondary : DockCandy.secondaryOffset(runningIndicator.width)
                                    anchors.alignWhenCentered: false
                                    anchors.bottom: runningIndicator.bottom
                                    width: dockMotion.spatial ? runningIndicator.splitPose.dotWidth : 6
                                    height: runningIndicator.height
                                    radius: Math.min(width, height) / 2
                                    color: runningIndicator.color
                                    visible: opacity > 0 && width > 0
                                    function targetOpacity() {
                                        if (!dockMotion.spatial) return pinned.markerPose.multi ? 1 : 0;
                                        const p = runningIndicator.splitPose.progress;
                                        return p > 0 ? runningIndicator.opacity * (dockMotion.fade ? p : 1) : 0;
                                    }
                                    opacity: targetOpacity()
                                    Behavior on opacity {
                                        enabled: !dockMotion.spatial && dockMotion.fade && scene.dockShown && !secondWindowDot.snappingMotion
                                        NumberAnimation { duration: dockMotion.duration("fade") }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            // More running apps than icons: the rest are one tap away in 열린 창.
            TouchButton {
                id: dockOverflow
                objectName: "dockOverflow"
                theme: scene.theme
                visible: dock.overflowCount > 0
                onHoveredChanged: hovered ? dock.showBubble(label, dockOverflow, null, false) : dock.leaveBubble(dockOverflow)
                onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockOverflow, null, false) : dock.leaveBubble(dockOverflow)
                Layout.preferredWidth: dock.buttonSize
                Layout.preferredHeight: dock.buttonSize
                curve: dock.buttonSize / 2
                plain: true
                text: "+" + dock.overflowCount
                label: "열린 앱 " + dock.overflowCount + "개 더 보기"
                Accessible.description: "앱 바에 다 들어가지 않은 앱을 열린 창에서 봅니다."
                onClicked: scene.openPage("windows", "dock-windows")
            }
            Rectangle {
                Layout.preferredWidth: 1
                Layout.preferredHeight: 28
                Layout.leftMargin: 8
                Layout.rightMargin: 8
                color: scene.theme.tint
            }
            TouchButton {
                id: dockHome
                objectName: "dockHome"
                theme: scene.theme
                onHoveredChanged: hovered ? dock.showBubble(label, dockHome, null, false) : dock.leaveBubble(dockHome)
                onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockHome, null, false) : dock.leaveBubble(dockHome)
                Layout.preferredWidth: dock.buttonSize
                Layout.preferredHeight: dock.buttonSize
                curve: dock.buttonSize / 2
                iconSize: 24
                label: scene.homeAction === "Overview" ? "한눈에 보기" : "바탕 화면 보기"
                symbol: "user-home"
                visible: !!scene.homeAction
                plain: true
                onClicked: scene.showHome()
            }
            TouchButton {
                id: dockWindows
                objectName: "dockWindows"
                theme: scene.theme
                onHoveredChanged: hovered ? dock.showBubble(label, dockWindows, null, false) : dock.leaveBubble(dockWindows)
                onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockWindows, null, false) : dock.leaveBubble(dockWindows)
                Layout.preferredWidth: dock.buttonSize
                Layout.preferredHeight: dock.buttonSize
                curve: dock.buttonSize / 2
                iconSize: 24
                symbol: "preferences-system-windows"
                label: "열린 창"
                plain: true
                onClicked: scene.openPage("windows", "dock-windows")
            }
            TouchButton {
                id: dockControls
                objectName: "dockReachControls"
                theme: scene.theme
                // On extremely narrow outputs preserve existing dock targets.
                // The top status chip remains a direct button alternative.
                visible: scene.reachHand !== "off" && scene.targetScreen.width >= 480
                Layout.preferredWidth: dock.buttonSize
                Layout.preferredHeight: dock.buttonSize
                curve: dock.buttonSize / 2
                iconSize: 24
                symbol: "preferences-system"
                label: "제어 센터"
                plain: true
                onHoveredChanged: hovered ? dock.showBubble(label, dockControls, null, false) : dock.leaveBubble(dockControls)
                onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockControls, null, false) : dock.leaveBubble(dockControls)
                onClicked: scene.openPage("controls")
            }
        }
    }
    MaterialSurface {
        id: bubble
        objectName: "bubble"
        theme: scene.theme
        surfaceRole: "dock"
        decorative: false
        readonly property bool pinnedApp: !!dock.bubbleRow && dock.bubbleRow.pinned === true
        // Where the app sits among the saved pins, for moving it a place.
        readonly property int pinIndex: !pinnedApp || !dock.bubbleRow.entry ? -1
            : DockEntries.pinIndex(scene.dockPinOrder,dock.bubbleRow.entry,Artwork.AppIcons.entries,Artwork.AppIcons.exactEntries)
        readonly property real anchorX: dock.bubbleItem ? dock.bubbleItem.mapToItem(dockBody.parent, dock.bubbleItem.width / 2, 0).x : parent.width / 2
        readonly property color text: scene.theme.isDark ? scene.theme.ink : scene.theme.paper
        visible: dock.bubbleShown
        x: Math.max(4, Math.min(parent.width - width - 4, anchorX - width / 2))
        y: dockBody.y - height - 10
        width: Math.min(parent.width - 8, Math.max(bubbleTitle.implicitWidth, bubbleActions.visible ? bubbleActions.width : 0, previewStrip.implicitWidth) + 24)
        height: bubbleColumn.implicitHeight + (dock.bubbleMenu ? 20 : 14)
        radius: dock.bubbleMenu ? 18 : height / 2
        color: scene.theme.isDark ? scene.theme.card : scene.theme.ink
        // The label or menu pops up out of its icon: it grows from its
        // lower edge and rises into place, on the dock's own motion recipe.
        readonly property real pop: dockMotion.spatial ? Math.max(0, Math.min(1, bubblePose.reveal)) : 1
        readonly property real paintLift: dockMotion.spatial ? Math.max(0, Math.min(10, bubblePose.poseY)) : 0
        scale: dockMotion.spatial ? Math.max(0.9, Math.min(1, bubblePose.poseScale)) : 1
        opacity: dockMotion.fade ? bubblePose.fadeAmount : 1
        transformOrigin: Item.Bottom
        transform: Translate { y: bubble.paintLift }
        HoverHandler {
            id: bubbleHover
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            enabled: dock.bubbleMenu
            onHoveredChanged: {
                if (hovered) {
                    previewLeave.stop();
                    bubbleRest.stop();
                } else if (dock.bubbleAuto) previewLeave.restart();
                else if (dock.bubbleMenu) bubbleRest.restart();
            }
        }
        Column {
            id: bubbleColumn
            anchors.centerIn: parent
            width: parent.width - 24
            spacing: 8
            Text {
                id: bubbleTitle
                anchors.horizontalCenter: parent.horizontalCenter
                width: parent.width
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignHCenter
                text: dock.bubbleText
                textFormat: Text.PlainText
                color: bubble.text
                font.family: scene.theme.fontFamily
                font.variableAxes: scene.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: scene.theme.typeScale.control
            }
            Flickable {
                id: previewStrip
                objectName: "dockWindowCards"
                visible: dock.bubbleMenu && dock.previewRows.length > 0
                width: parent.width
                implicitWidth: visible ? Math.min(360, dock.previewRows.length * 168 + Math.max(0, dock.previewRows.length - 1) * 6) : 0
                height: visible ? (scene.sessionExtras && scene.sessionExtras.liveThumbnails ? 186 : 108) : 0
                contentWidth: previewCards.implicitWidth
                contentHeight: height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                flickableDirection: Flickable.HorizontalFlick
                // As in the icon row: a resting finger holds the cards still.
                readonly property int interactionLocks: previewHold.count
                readonly property bool holdLocked: previewHold.locked
                function acquireScrollLock(immediate) { return previewHold.acquire(immediate); }
                function releaseScrollLock(token) { previewHold.release(token); }
                ScrollContactLock {
                    id: previewHold
                    presentationActive: previewStrip.visible && previewStrip.enabled && !!previewStrip.Window.window
                        && previewStrip.Window.visibility !== Window.Hidden && previewStrip.Window.visibility !== Window.Minimized
                    dragging: previewStrip.dragging
                    onLockStarted: previewStrip.cancelFlick()
                }
                interactive: !holdLocked
                Row {
                    id: previewCards
                    spacing: 6
                    Repeater {
                        model: windowCardRows
                        SquircleSurface {
                            id: windowCard
                            required property string windowKey
                            required property string windowTitle
                            required property bool minimized
                            required property bool captureAllowed
                            width: Math.min(168, previewStrip.width)
                            height: previewStrip.height
                            radius: 14
                            color: scene.theme.card
                            objectName: "dockWindowCard-" + windowKey
                            readonly property bool entering: previewArrival.running
                            // The preview's descriptive header moves, but
                            // the open/close buttons keep their full hit slots.
                            opacity: dockMotion.fade ? previewArrival.fadeAmount : 1
                            MotionTransition {
                                id: previewArrival
                                objectName: "dockWindowEntry-" + windowCard.windowKey
                                visible: false
                                style: dockMotion
                                presentationActive: dock.bubbleShown && dock.bubbleMenu
                                animateOnCompleted: presentationActive
                                entryX: 0
                                entryY: dockMotion.spatial ? Math.min(8, dockMotion.travel) : 0
                                entryScale: dockMotion.spatial ? 0.94 : 1
                            }
                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: 6
                                spacing: 4
                                Loader {
                                    id: livePreview
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: visible ? 74 : 0
                                    visible: !!scene.sessionExtras && scene.sessionExtras.liveThumbnails
                                    asynchronous: true
                                    objectName: "dockLivePreview-" + windowCard.windowKey
                                    active: DockCandy.previewAllowed(dock.bubbleShown && dock.bubbleMenu && previewStrip.visible,
                                        visible, windowCard.captureAllowed, windowCard.minimized, windowCard.windowKey,
                                        windowCard.x, windowCard.width, previewStrip.contentX, previewStrip.width)
                                    source: active ? Qt.resolvedUrl("DockLiveThumbnail.qml") : ""
                                    // A retained delegate can receive a new model key. Keep the
                                    // capture target bound, rather than retaining onLoaded's snapshot.
                                    onLoaded: if (item) item.windowId = Qt.binding(() => windowCard.windowKey)
                                }
                                RowLayout {
                                    id: previewHeader
                                    objectName: "dockWindowHeader-" + windowCard.windowKey
                                    Layout.fillWidth: true
                                    scale: dockMotion.spatial ? Math.max(0.94, Math.min(1, previewArrival.poseScale)) : 1
                                    transform: Translate {
                                        y: dockMotion.spatial ? Math.max(0, Math.min(previewHeader.height * (1 - previewHeader.scale) / 2,
                                            previewArrival.poseY)) : 0
                                    }
                                    Image {
                                        Layout.preferredWidth: 24
                                        Layout.preferredHeight: 24
                                        sourceSize: Qt.size(48, 48)
                                        fillMode: Image.PreserveAspectFit
                                        source: dock.bubbleRow ? Artwork.AppIcons.source(dock.bubbleRow.entry, "", "application-x-executable") : ""
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true
                                        text: windowCard.windowTitle + (windowCard.minimized ? " · 최소화" : "")
                                        color: scene.theme.ink
                                        textFormat: Text.PlainText
                                        font.family: scene.theme.fontFamily
                                        font.pixelSize: scene.theme.typeScale.caption
                                        elide: Text.ElideRight
                                        wrapMode: Text.Wrap
                                        maximumLineCount: 2
                                    }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    TouchButton {
                                        objectName: "dockWindowOpen-" + windowCard.windowKey
                                        theme: scene.theme
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 1
                                        text: "열기"
                                        label: windowCard.windowTitle + " 열기"
                                        Keys.onEscapePressed: dock.restoreBubbleFocus()
                                        onClicked: dock.windowAction(windowCard.windowKey, false)
                                    }
                                    TouchButton {
                                        objectName: "dockWindowClose-" + windowCard.windowKey
                                        theme: scene.theme
                                        Layout.preferredWidth: 48
                                        symbol: "window-close"
                                        label: windowCard.windowTitle + " 닫기"
                                        Keys.onEscapePressed: dock.restoreBubbleFocus()
                                        onClicked: dock.windowAction(windowCard.windowKey, true)
                                    }
                                }
                            }
                        }
                    }
                }
            }
            // A short menu is one row; a longer one wraps instead of leaving the screen.
            Flow {
                id: bubbleActions
                visible: dock.bubbleMenu
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 6
                property real naturalWidth: 0
                function measure() {
                    let total = 0;
                    for (let i = 0; i < bubbleChoices.count; ++i) {
                        const item = bubbleChoices.itemAt(i);
                        if (item) total += item.implicitWidth;
                    }
                    naturalWidth = total + Math.max(0, bubbleChoices.count - 1) * spacing;
                }
                width: Math.min(naturalWidth, Math.max(48, bubble.parent.width - 32))
                Repeater {
                    id: bubbleChoices
                    model: !dock.bubbleMenu ? [] : [["new", "새 창"]].concat(
                        !!dock.bubbleRow && dock.bubbleRow.running && scene.canCloseApps ? [["close", dock.previewRows.length ? "모두 닫기" : "창 닫기"]] : [],
                        [["pin", bubble.pinnedApp ? "앱 바에서 빼기" : "앱 바에 고정"]],
                        bubble.pinIndex > 0 ? [["forward", "앞으로 옮기기"]] : [],
                        bubble.pinIndex >= 0 && bubble.pinIndex < scene.dockPinOrder.length - 1 ? [["backward", "뒤로 옮기기"]] : [])
                    onItemAdded: bubbleActions.measure()
                    onItemRemoved: bubbleActions.measure()
                    QQC.Button {
                        id: choice
                        objectName: "dockMenuChoice-" + index
                        required property var modelData
                        implicitHeight: Math.max(48, contentItem.implicitHeight + 12)
                        implicitWidth: Math.max(48, contentItem.implicitWidth + leftPadding + rightPadding)
                        leftPadding: 12
                        rightPadding: 12
                        required property int index
                        // Reachable with Tab and the arrow keys once the menu key has opened the menu.
                        focusPolicy: Qt.StrongFocus
                        Accessible.name: modelData[1]
                        Keys.onEscapePressed: dock.restoreBubbleFocus()
                        function activateFromKey(event) {
                            event.accepted = true;
                            if (!event.isAutoRepeat) click();
                        }
                        Keys.onReturnPressed: event => activateFromKey(event)
                        Keys.onEnterPressed: event => activateFromKey(event)
                        Keys.onLeftPressed: nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason)
                        Keys.onRightPressed: nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason)
                        onImplicitWidthChanged: bubbleActions.measure()
                        onActiveFocusChanged: if (activeFocus) dock.bubbleFocusKind = modelData[0]
                        // The keyboard lands on the first choice, or on the one it
                        // had before the menu was rebuilt (a move keeps "옮기기").
                        Component.onCompleted: {
                            if (!dock.bubbleByKey) return;
                            const kinds = (bubbleChoices.model || []).map(choice => choice[0]);
                            const wanted = dock.bubbleFocusKind;
                            const target = kinds.includes(wanted) ? wanted
                                : wanted === "forward" && kinds.includes("backward") ? "backward"
                                : wanted === "backward" && kinds.includes("forward") ? "forward" : kinds[0];
                            if (modelData[0] === target) forceActiveFocus(Qt.TabFocusReason);
                        }
                        onClicked: {
                            // Hiding the menu destroys this button, and its context
                            // with it: take what the action needs first.
                            const row = dock.bubbleRow;
                            const kind = modelData[0];
                            const source = dock.bubbleItem;
                            const byKey = dock.bubbleByKey;
                            const panel = dock;
                            const shell = dock.scene;
                            panel.hideBubble();
                            if (!row) return;
                            if (kind === "new") shell.launchNewWindow(row.entry);
                            else if (kind === "close") shell.closeAppWindows(row,source);
                            else if (kind === "forward" || kind === "backward") {
                                // The menu comes back on the moved icon for another step.
                                if (shell.movePinned(row.entry, kind === "forward" ? -1 : 1))
                                    Qt.callLater(panel.reopenMenu, source, kind, byKey);
                            } else shell.togglePinned(row.entry);
                        }
                        // The choice's input area stays put; its face follows the finger.
                        PointerPull { id: choicePull; objectName: "dockMenuChoicePull"; control: choice; theme: scene.theme; pressed: choice.down }
                        background: Rectangle {
                            radius: height / 2
                            color: Qt.rgba(bubble.text.r, bubble.text.g, bubble.text.b, choice.down || choice.visualFocus ? 0.34 : 0.16)
                            transform: Translate { x: choicePull.offset.x; y: choicePull.offset.y }
                        }
                        contentItem: Text {
                            transform: Translate { x: choicePull.offset.x; y: choicePull.offset.y }
                            text: choice.modelData[1]
                            verticalAlignment: Text.AlignVCenter
                            color: bubble.text
                            font.family: scene.theme.fontFamily
                            font.variableAxes: scene.theme.fontAxes(Font.Normal)
                            font.pixelSize: scene.theme.typeScale.control
                        }
                    }
                }
            }
        }
    }
    Item {
        id: edgeArea
        objectName: "edgeArea"
        // Only the centre grip captures input. The sides still reach the app.
        width: scene.dockAutomatic && scene.page === "" && !scene.dockShown ? Math.min(144, parent.width) : 0
        // With touch gestures on, the dock only answers an upward swipe, so
        // the grip stays a thin strip: a tap on an app's bottom controls
        // reaches the app instead of popping the dock up.
        height: width > 0 ? (scene.gesturesEnabled ? 20 : 48) : 0
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        Rectangle {
            objectName: "dockEdgePill"
            // A hidden app bar still says that a window is waiting.
            readonly property bool attention: scene.attentionIds.length > 0
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: scene.gesturesEnabled ? 5 : Math.round((parent.height - height) / 2)
            width: Math.min(attention ? 64 : 40, parent.width)
            height: 5
            radius: height / 2
            visible: !scene.dockShown && edgeArea.width > 0
            color: attention ? scene.theme.berry : scene.theme.secondary
            opacity: attention ? 1 : 0.75
        }
        // A mouse reveals the dock only from the last few pixels of the
        // screen, and only after resting there: passing over the bottom of a
        // video, a chat box or a terminal does not pop it up. With touch
        // gestures off, a tap on the 48px grip reveals it at once; with
        // them on, touch must swipe it up.
        Item {
            id: edgeHoverStrip
            objectName: "edgeHoverStrip"
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: Math.min(8, parent.height)
            HoverHandler {
                id: edgeHover
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                onHoveredChanged: {
                    if (hovered && !edgeSwipe.pressed && !edgePress.pressed) edgeDwell.restart();
                    else edgeDwell.stop();
                }
            }
        }
        Timer {
            id: edgeDwell
            objectName: "edgeDwell"
            interval: scene.fullscreenWindow ? 360 : 180
            // Touch can synthesize hover before its press has been delivered.
            onTriggered: if (edgeHover.hovered && !edgeSwipe.pressed && !edgePress.pressed)
                scene.revealDock(false, false)
        }
        TapHandler {
            id: edgePress
            objectName: "dockEdgePress"
            // A touch tap never reveals the dock while gestures are on.
            acceptedDevices: scene.gesturesEnabled ? (PointerDevice.Mouse | PointerDevice.TouchPad) : PointerDevice.AllDevices
            gesturePolicy: TapHandler.DragThreshold
            onPressedChanged: if (pressed) edgeDwell.stop()
            onTapped: (point) => {
                const touch = point.device.type === PointerDevice.TouchScreen;
                if (touch && scene.gesturesEnabled) return;
                scene.revealDock(false, touch);
            }
        }
        SwipeGesture {
            id: edgeSwipe
            objectName: "edgeSwipe"
            visualSmoothing: dockMotion.resolved.gestureVelocitySmoothing
            distanceSensitivity: dockMotion.resolved.gestureDistanceSensitivity
            flickSensitivity: dockMotion.resolved.gestureFlickSensitivity
            deviceFactors: dockMotion.resolved.gestureDeviceFactors
            holdDuration: dockMotion.resolved.gestureHoldDuration
            anchors.fill: parent
            z: 1
            enabled: scene.gesturesEnabled
            axis: Qt.Vertical
            direction: -1
            dragThreshold: 8
            commitDistance: 32
            minimumFlickDistance: 16
            onPressedChanged: if (pressed) edgeDwell.stop()
            onCommitted: scene.revealDock(false, true)
        }
    }
}
