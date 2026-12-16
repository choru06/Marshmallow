pragma ComponentBehavior: Bound
import QtQuick
import "ThemeCatalog.js" as Catalog
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "motion.js" as Motion
import "gesture.js" as Gesture
import "ReachLayout.js" as Reach
import "standalone" as StandaloneUi

FocusScope {
    id: view
    required property var stateModel
    readonly property var theme: stateModel.theme
    property bool snappingMotion: false
    MotionStyle {
        id: motion
        theme: view.theme
        channel: "sheet"
        onSignatureChanged: {
            if (!pageMotion || !panel) return;
            view.cancelGestures();
            view.stopSharedEntry();
            pageMotion.settle();
            view.snappingMotion = true;
            panel.layoutWidth = Qt.binding(() => panel.targetWidth);
            panel.layoutHeight = Qt.binding(() => panel.targetHeight);
            view.snappingMotion = false;
        }
    }
    property real reveal: 1
    readonly property string shown: stateModel.displayedPage
    // IPC performance probes must observe the requested page's loaded item,
    // not just the surrounding sheet or an outgoing page.
    readonly property bool pageReady: !!pageLoader.item && pageLoader.status === Loader.Ready
        && pageLoader.itemPage === shown && shown === stateModel.page
    // Only the live destination, never the predictive preview or an outgoing page.
    readonly property var sessionControls: pageReady && shown === "controls" ? pageLoader.item : null
    readonly property bool full: shown === "apps"
    readonly property bool quick: shown === "controls" || wide || shown === "notifications" || shown === "memo" || shown === "tasks" || shown === "tips" || shown === "shortcuts" || shown === "capture"
    readonly property bool sub: wide || shown === "notifications" || shown === "memo" || shown === "tasks" || shown === "tips" || shown === "shortcuts" || shown === "capture"
    readonly property bool wide: shown === "settings" || shown === "appearance" || shown === "motion" || shown === "app-lab" || shown === "weather" || shown === "wallpaper" || shown === "nightlight" || shown === "tools" || shown === "remote"
    // The standalone wallpaper page opens from, and returns to, the weather page.
    // Preserve the origin of a detail such as Appearance even through its
    // Motion subpage. Direct launcher links retain their normal back target.
    property string settingsChild: ""
    readonly property string backPage: shown === "motion" ? "appearance" : shown === "wallpaper" ? "weather"
        : settingsChild !== "" && shown === settingsChild ? "settings" : "controls"
    // Where the sheet was opened from. "lead" (the app chip at the top left)
    // grows a regular sheet from that corner instead of the dock at the bottom.
    // Full-screen and status-chip (quick) sheets keep their own places.
    property string sheetOrigin: ""
    readonly property bool leading: sheetOrigin === "lead" && !full && !quick
    // Sheets hanging from the top close by an upward pull on a grip under them.
    readonly property string reachHand: Reach.hand(theme.reachHand)
    readonly property bool reachable: !full && reachHand !== "off"
    readonly property bool fromTop: !reachable && (quick || leading)
    // A saved preference can change while a sheet is open. Cancel every
    // captured gesture before interpreting the new geometry or grip direction.
    onReachHandChanged: {
        if (!sharedReady) return;
        cancelGestures();
        stopSharedEntry();
        sheetTransition.settle();
        pageMotion.settle();
        snappingMotion = true;
        panel.layoutWidth = Qt.binding(() => panel.targetWidth);
        panel.layoutHeight = Qt.binding(() => panel.targetHeight);
        snappingMotion = false;
    }
    readonly property bool closing: stateModel.page === ""
    readonly property real motionOffset: sheetTransition.poseY
    readonly property real motionOffsetX: sheetTransition.poseX
    readonly property bool presentationAnimating: sheetTransition.running || gestureDeparture.running || sharedAnimating
    property rect sharedSourceRect: Qt.rect(0, 0, 0, 0)
    property real sharedSourceRadius: 0
    property bool sharedReady: false
    property real sharedProgress: 1
    readonly property bool sharedAnimating: sharedStart.running || sharedClock.running
    readonly property bool chipMorph: !reachable && motion.spatial
        && ((sheetOrigin === "lead" && shown === "windows") || (sheetOrigin === "status" && shown === "controls"))
        && Motion.validSharedRect(sharedSourceRect, width, height)
    readonly property real chipOvershoot: chipMorph ? Math.max(0, Math.min(0.28, sheetTransition.reveal - 1)) : 0
    readonly property real chipProgress: Math.max(0, Math.min(1, sheetTransition.reveal))
    readonly property bool sharedAvailable: !reachable && !chipMorph && motion.spatial && motion.resolved.sheetSharedElement > 0
        && Motion.validSharedRect(sharedSourceRect, width, height)
    readonly property var sharedPose: Motion.sharedElementPose(sharedSourceRect, panelBounds,
        sharedSourceRadius, panelRadius, sharedProgress, sharedAvailable ? motion.resolved.sheetSharedElement : 0)
    readonly property real sharedContentOpacity: sharedAnimating && sharedAvailable ? sharedPose.contentOpacity : 1
    function stopSharedEntry() {
        if (!sharedReady) return;
        sharedStart.stop();
        sharedClock.stop();
        sharedProgress = 1;
    }
    function requestSharedEntry() {
        stopSharedEntry();
        if (!sharedReady || closing || !sharedAvailable || motion.duration("enter") <= 0) return;
        sharedProgress = 0;
        sharedStart.restart();
    }
    onSharedAvailableChanged: if (!sharedAvailable && sharedReady) stopSharedEntry()
    onClosingChanged: if (sharedReady) {
        if (closing) stopSharedEntry();
        else requestSharedEntry();
    }
    Timer {
        id: sharedStart
        interval: 0
        onTriggered: {
            if (!view.closing && view.sharedAvailable) sharedClock.restart();
            else view.stopSharedEntry();
        }
    }
    NumberAnimation {
        id: sharedClock
        objectName: "sheetSharedClock"
        target: view
        property: "sharedProgress"
        from: 0
        to: 1
        duration: motion.duration("enter")
        // Geometry interpolation stays monotone; spring remains on the
        // independent panel pose and is not allowed to invert the rectangle.
        easing.type: Easing.OutCubic
    }
    MotionTransition {
        id: sheetTransition
        objectName: "sheetMotionTransition"
        style: motion
        shown: !view.closing
        // A downward pull on a top chip owns the sheet's progress until release.
        tracking: view.pullTracking
        function follow() { Motion.followEdgePull(sheetTransition); }
        trackProgress: Math.max(0, Number(view.stateModel.pullProgress) || 0)
        trackVelocity: Number(view.stateModel.pullVelocity) || 0
        entryY: view.fromTop ? -view.topDrop : motion.entryY * (view.full ? 1.25 : 1)
        exitY: view.fromTop ? -view.topDrop : motion.exitY * (view.full ? 1.25 : 1)
        entryScale: view.full ? 1 : view.anchoredScale(motion.entryScale)
        exitScale: view.full ? 1 : view.anchoredScale(motion.exitScale)
        measurePaintVelocity: !!panelShadow.item && panelShadow.item.gpuTrailAvailable
    }
    // A sheet hanging from a chip grows out of that chip's corner by a small,
    // fixed amount (with the top slide), so it reads as opened from there:
    // 0.96 from the app chip at the top left, 0.97 from the status chips at
    // the top right. The recipe still decides whether there is any scale at
    // all; a fade-only or reduced recipe keeps 1. Dock sheets rise as the recipe says.
    // Sheets hanging from the top drop down from above and lift back up: a
    // clear vertical travel (72-120px, scaled by the recipe), whatever the
    // recipe's own entry style. Reduced or still motion keeps them in place.
    readonly property real topDrop: !motion.spatial || !(motion.travel > 0) ? 0
        : Math.round(Math.max(72, Math.min(120, motion.travel * 1.6)))
    readonly property bool pullTracking: stateModel.pullActive === true && stateModel.pullPage === shown
    readonly property real transitionFade: sheetTransition.fadeAmount
    // Background dimming is a measure of how much the sheet occupies the
    // screen, not a separate animation. Clamp spring overshoot to avoid a
    // dark flash at settlement; a reversed pull keeps its current lighting.
    readonly property real backdropProgress: Math.max(0, Math.min(1, sheetTransition.reveal))
    readonly property real backdropOpacity: backdropProgress
        * (chipMorph ? 1 : 1 - 0.45 * Math.min(1, Math.abs(dragY) / 160))
    function anchoredScale(recipe) {
        if (!(recipe < 1)) return recipe;
        return leading ? 0.96 : quick ? 0.97 : recipe;
    }
    readonly property int inset: width < 560 ? 8 : 12
    readonly property int pad: full ? (width < 580 ? 16 : 40) : width < 560 ? 16 : 20
    readonly property rect panelBounds: Qt.rect(panel.x, panel.y, panel.width, panel.height)
    // Keep the sheet concentric with its cards across compact and wide insets.
    readonly property real panelRadius: panel.radius
    readonly property int shadowPadding: panelShadow.item ? panelShadow.item.padding : 0
    // The window sheet's second step names what it does.
    readonly property bool choosingPair: shown === "windows" && !!pageLoader.item && pageLoader.item.choosingPair === true
    readonly property bool operationBusy: shown === "windows" && pageLoader.item ? pageLoader.item.operationBusy === true : false
    readonly property bool gesturesEnabled: theme.touchGesturesEnabled !== false && !operationBusy
    readonly property bool positionalMotion: motion.spatial
    readonly property var dismissGesture: fromTop || reachable ? lowerGrip.gesture : upperGrip.gesture
    readonly property bool dragging: dismissGesture.active || backSwipe.active
    property bool gestureClosing: false
    property real closingOffset: 0
    property real restingX: 0
    property real restingY: 0
    property real gestureBaseX: 0
    property real gestureBaseY: 0
    // Page model and displayedPage may notify in different orders. A guarded
    // handoff keeps the painted pose stable throughout both notifications.
    property bool backHandoff: false
    // The destination is an actual, non-interactive page instance. Its
    // logical name is frozen for the lifetime of this pointer session.
    property string previewPage: ""
    property real backAlignmentX: 0
    readonly property real paintedDragX: dragX + backAlignmentX
    readonly property bool predictiveEnabled: positionalMotion && motion.resolved.sheetBackPreview > 0
    readonly property var previewPose: Motion.backPreviewPose(dragX, backSwipe.effectiveCommitDistance, motion.resolved.sheetBackPreview)
    readonly property bool predictiveVisible: predictiveEnabled && previewPage !== "" && previewPose.opacity > 0
    function beginBackPreview() {
        // Weather and Settings have their own search/category state; do not
        // preview an unrelated category or build a second active settings page.
        if (!predictiveEnabled || !sub || backPage === "weather" || backPage === "settings") return;
        // Never instantiate a second editable page with navigation handlers.
        previewPage = backPage;
    }
    function clearBackPreview() { previewPage = ""; }
    // Input remains direct up to the detent; paint resistance thereafter
    // uses the same value on the last drag frame and the first release frame.
    readonly property var verticalResponse: motion.dragResponse(dismissGesture.translation, dismissGesture.effectiveCommitDistance, gestureBaseY)
    readonly property var horizontalResponse: motion.boundedDragResponse(backSwipe.translation,
        backSwipe.effectiveCommitDistance, gestureBaseX, 0, panel.width * 0.35)
    readonly property real liveY: verticalResponse.offset
    readonly property real liveX: horizontalResponse.offset
    readonly property real dragY: positionalMotion ? (gestureClosing ? closingOffset
        : dismissGesture.active ? liveY : restingY) : 0
    readonly property real dragX: positionalMotion ? (backSwipe.active ? liveX : restingX) : 0
    readonly property real titleLagX: motion.layerLag(dragX, backSwipe.active
        ? motion.boundaryVelocity(horizontalResponse, backSwipe.visualVelocity)
        : horizontalRebound.running && horizontalRebound.velocities.length ? horizontalRebound.velocities[0] : 0, 5)
    readonly property real titleLagY: motion.layerLag(dragY, dismissGesture.active
        ? dismissGesture.visualVelocity * verticalResponse.gain
        : verticalRebound.running && verticalRebound.velocities.length ? verticalRebound.velocities[0] : 0, 5)
    property int navigationDirection: 1
    property string previousShown: ""
    function navigationParent(page) {
        if (page === "motion") return "appearance";
        if (page === "wallpaper") return "weather";
        if (["settings", "appearance", "app-lab", "weather", "tools", "remote", "notifications", "memo", "tasks", "tips", "capture", "nightlight", "shortcuts"].includes(page))
            return "controls";
        return "";
    }
    readonly property real pageOffset: positionalMotion ? pageMotion.poseX : 0
    readonly property real pageScale: positionalMotion ? pageMotion.poseScale : 1
    function returnVertical(velocity) {
        if (gestureClosing || verticalRebound.running) return;
        if (!positionalMotion) restingY = 0;
        else {
            verticalRebound.start([motion.gesturePlan(restingY, 0, velocity || 0, "settle")]);
        }
    }
    function returnHorizontal(velocity) {
        if (horizontalRebound.running) return;
        if (!positionalMotion) {
            restingX = 0;
            backAlignmentX = 0;
            clearBackPreview();
        } else {
            const primary = motion.boundedGesturePlan(restingX, 0, velocity || 0, "settle",
                Math.min(0, restingX), Math.max(restingX, panel.width * 0.35));
            const duration = primary.duration || (Math.abs(backAlignmentX) > 0.001 ? motion.duration("settle") : 0);
            const alignment = Motion.kineticPlan(motion.resolved, backAlignmentX, 0, 0, duration, "settle");
            horizontalRebound.start([primary, alignment]);
            if (!horizontalRebound.running) clearBackPreview();
        }
    }
    KineticDriver {
        id: verticalRebound
        onSampled: values => view.restingY = values[0]
    }
    KineticDriver {
        id: horizontalRebound
        onSampled: values => {
            view.restingX = values[0];
            view.backAlignmentX = values[1];
        }
        onRunningChanged: if (!running && !backSwipe.pressed && !backSwipe.active && view.restingX === 0)
            view.clearBackPreview()
    }
    // Keep the presentation alive until the pulled sheet has actually cleared
    // its edge, even if its independent opacity/reveal finished earlier.
    KineticDriver {
        id: gestureDeparture
        onSampled: values => view.closingOffset = values[0]
    }
    Connections {
        target: view.dismissGesture
        function onPressedChanged() {
            if (view.dismissGesture.pressed) {
                verticalRebound.stop();
                view.gestureBaseY = view.restingY;
            } else Qt.callLater(() => {
                if (!view.dismissGesture.pressed && !view.dismissGesture.active) view.returnVertical();
            });
        }
        function onActiveChanged() {
            if (view.dismissGesture.active) verticalRebound.stop();
            else view.restingY = view.liveY;
        }
        function onCanceled() { view.returnVertical(view.dismissGesture.visualVelocity * view.verticalResponse.gain); }
    }
    Connections {
        target: backSwipe
        function onPressedChanged() {
            if (backSwipe.pressed) {
                horizontalRebound.stop();
                view.gestureBaseX = view.restingX;
            } else Qt.callLater(() => {
                if (!backSwipe.pressed && !backSwipe.active) view.returnHorizontal();
            });
        }
        function onActiveChanged() {
            if (backSwipe.active) {
                horizontalRebound.stop();
                view.beginBackPreview();
            } else view.restingX = view.liveX;
        }
        function onCanceled() {
            const velocity = motion.boundaryVelocity(view.horizontalResponse, backSwipe.visualVelocity);
            view.returnHorizontal(velocity);
        }
    }
    function cancelGestures() {
        if (upperGrip) upperGrip.gesture.cancel();
        if (lowerGrip) lowerGrip.gesture.cancel();
        if (backSwipe) backSwipe.cancel();
        if (pairPad) pairPad.abort();
        gestureClosing = false;
        gestureDeparture.stop();
        closingOffset = 0;
        verticalRebound.stop();
        horizontalRebound.stop();
        restingX = 0;
        restingY = 0;
        gestureBaseX = 0;
        gestureBaseY = 0;
        backAlignmentX = 0;
        clearBackPreview();
    }
    function dismissFromGrip() {
        if (operationBusy) return;
        const fromSwipe = dismissGesture.finishing && dismissGesture.translation !== 0;
        const velocity = dismissGesture.visualVelocity * verticalResponse.gain;
        closingOffset = liveY;
        gestureClosing = true;
        verticalRebound.stop();
        if (fromSwipe && positionalMotion) {
            // Start at the exact released pose and fly toward the same edge.
            // A swipe remains directional even with a zoom/fade entry recipe.
            const distance = Math.max(Math.abs(closingOffset), panel.height + inset + shadowPadding);
            const destination = (fromTop ? -1 : 1) * distance;
            gestureDeparture.start([motion.gesturePlan(closingOffset, destination, velocity, "exit")]);
        }
        closePage();
    }
    function goBack(fromSwipe) {
        if (!sub || operationBusy) return;
        const previousPage = stateModel.page;
        const destination = backPage;
        const origin = focusOrigins[destination] || null;
        const carry = fromSwipe === true && positionalMotion ? liveX : 0;
        const velocity = motion.boundaryVelocity(horizontalResponse, backSwipe.visualVelocity);
        backHandoff = fromSwipe === true && positionalMotion;
        const alignDestination = backHandoff && predictiveVisible && backPreviewLoader.status === Loader.Ready;
        const previewX = alignDestination ? backPreview.x : 0;
        if (backHandoff) {
            horizontalRebound.stop();
            restingX = carry;
            pageMotion.settle();
        }
        stateModel.openPage(destination);
        // Land on the control that opened this sub-page, once its page exists.
        if (origin && stateModel.page === destination) {
            pendingFocusRestore = {page: destination, name: origin.name, keyboard: origin.keyboard};
            Qt.callLater(view.restoreFocusOrigin);
        }
        const handedOff = backHandoff && stateModel.page !== previousPage;
        backHandoff = false;
        if (handedOff) {
            restingX = carry;
            // Align the newly loaded page to the painted destination, then
            // settle both geometry channels on the same finite clock.
            if (alignDestination) {
                backAlignmentX += previewX - panel.x;
                pageMotion.settle();
            }
            clearBackPreview();
            returnHorizontal(velocity);
        } else if (fromSwipe === true) returnHorizontal(0);
    }
    // Rotation, interruption and a new page never complete an old gesture.
    onWidthChanged: { cancelGestures(); stopSharedEntry(); }
    onHeightChanged: { cancelGestures(); stopSharedEntry(); }
    Connections {
        target: view.stateModel
        function onPageChanged() {
            if (view.stateModel.page === "") view.settingsChild = "";
            if (view.stateModel.page !== "" && !view.backHandoff) view.cancelGestures();
            if (view.pendingFocusRestore && view.stateModel.page !== view.pendingFocusRestore.page)
                view.pendingFocusRestore = null;
        }
    }
    // Which control had the keyboard on each page, by objectName, so going back
    // from a sub-page returns to the row or button that opened it.
    property var focusOrigins: ({})
    property var pendingFocusRestore: null
    function pageContains(item) {
        for (let node = item; node; node = node.parent)
            if (node === pageLoader.item) return true;
        return false;
    }
    function recordFocusOrigin() {
        const window = view.Window.window;
        const focused = window ? window.activeFocusItem : null;
        const owner = pageLoader.itemPage;
        if (!focused || !owner || !pageLoader.item || !pageContains(focused)) return;
        let named = focused;
        while (named && named !== pageLoader.item && !named.objectName) named = named.parent;
        if (!named || named === pageLoader.item || !named.objectName) return;
        const origins = Object.assign({}, focusOrigins);
        origins[owner] = {name: named.objectName, keyboard: focused.visualFocus === true || named.visualFocus === true};
        focusOrigins = origins;
    }
    function findNamed(item, name) {
        if (!item) return null;
        if (item.objectName === name) return item;
        const children = item.children || [];
        for (let i = 0; i < children.length; ++i) {
            const found = findNamed(children[i], name);
            if (found) return found;
        }
        return null;
    }
    function restoreFocusOrigin() {
        const request = pendingFocusRestore;
        // Wait until the destination page has actually been loaded.
        if (!request || shown !== request.page || pageLoader.itemPage !== request.page || !pageLoader.item) return;
        pendingFocusRestore = null;
        const target = findNamed(pageLoader.item, request.name);
        if (target && target.visible && target.enabled)
            target.forceActiveFocus(request.keyboard ? Qt.TabFocusReason : Qt.OtherFocusReason);
    }
    // A settings search result names a control on the page it opened. Some
    // controls only appear once the device has been read, so try for a while.
    readonly property string settingTarget: stateModel.pendingSettingTarget || ""
    property int settingAttempts: 0
    onSettingTargetChanged: {
        settingAttempts = 0;
        if (settingTarget === "") settingRetry.stop();
        else {
            settingRetry.restart();
            Qt.callLater(view.consumeSettingTarget);
        }
    }
    Timer { id: settingRetry; interval: 100; repeat: true; onTriggered: view.consumeSettingTarget() }
    function consumeSettingTarget() {
        const target = settingTarget;
        if (target === "") return;
        const page = pageLoader.item;
        let done = false;
        if (page && shown === stateModel.page && pageLoader.itemPage === shown) {
            if (shown === "controls" || shown === "settings")
                done = typeof page.focusControl === "function" && page.focusControl(target);
            else if (shown === "appearance") done = focusAppearanceSetting(target);
        }
        if (done || ++settingAttempts >= 30) {
            settingRetry.stop();
            stateModel.pendingSettingTarget = "";
            if (!done && typeof stateModel.showNotice === "function")
                stateModel.showNotice("해당 설정을 지금 확인할 수 없습니다. 기기 상태를 확인하고 다시 시도하세요.");
        }
    }
    // A group such as a segmented choice is focused through its own tab stop.
    function tabStop(item) {
        if (!item || !item.visible || !item.enabled) return null;
        if (item.activeFocusOnTab) return item;
        const children = item.children || [];
        for (let i = 0; i < children.length; ++i) {
            const found = tabStop(children[i]);
            if (found) return found;
        }
        return null;
    }
    // Focus only; the scroll view brings the focused control into sight.
    function focusAppearanceSetting(name) {
        let item = findNamed(pageLoader.item, name)
            || (name === "fontSelector" ? findNamed(pageLoader.item, "fontChoice") : null);
        // A closed backup section is reached through the button that opens it.
        if (name === "backupSection" && (!item || !item.visible)) item = findNamed(pageLoader.item, "backupToggle");
        // Reduced motion is disabled when all animation is already off. Focus
        // the controlling switch instead; do not turn animation back on.
        if (name === "reducedMotionToggle" && item && !item.enabled)
            item = findNamed(pageLoader.item, "animationsToggle");
        const control = tabStop(item);
        if (!control) return false;
        control.forceActiveFocus(Qt.TabFocusReason);
        return control.activeFocus;
    }
    Connections {
        target: view.Window.window
        ignoreUnknownSignals: true
        function onActiveFocusItemChanged() { view.recordFocusOrigin(); }
    }

    // True once the opening motion has finished, so later size changes can animate.
    property bool settled: false
    Component.onCompleted: {
        if (settingTarget !== "") {
            settingRetry.start();
            Qt.callLater(view.consumeSettingTarget);
        }
        settled = reveal >= 1;
        previousShown = shown;
        sharedReady = true;
        requestSharedEntry();
    }
    onRevealChanged: if (reveal >= 1) settled = true; else if (reveal <= 0) settled = false
    onShownChanged: {
        if (!backHandoff) cancelGestures();
        // Changing the scale origin during an in-flight entry would move its
        // painted bounds even if x/scale themselves remain continuous.
        if (pageMotion && !pageMotion.running)
            navigationDirection = navigationParent(previousShown) === shown
                || (shown === "settings" && previousShown === settingsChild) ? -1 : 1;
        if (previousShown === "settings" && navigationParent(shown) === "controls") settingsChild = shown;
        else if (["apps", "controls", "windows", "settings"].includes(shown)) settingsChild = "";
        previousShown = shown;
        if (settled && !chipMorph && !backHandoff && pageMotion) pageMotion.replayContinuous();
    }
    // A busy operation (두 창 나란히) keeps the sheet; say why instead of ignoring.
    property string refusalMessage: ""
    Timer { id: refusalRest; interval: 4000; onTriggered: view.refusalMessage = "" }
    onOperationBusyChanged: if (!operationBusy) { refusalRest.stop(); refusalMessage = ""; }
    function refuseWhileBusy() {
        refusalMessage = "작업이 끝나면 닫을 수 있습니다";
        refusalRest.restart();
    }
    function closePage() {
        if (operationBusy) {
            refuseWhileBusy();
            return false;
        }
        stateModel.page = "";
        return true;
    }
    // Esc and Back leave the innermost layer first: a sub-page returns to the
    // page it came from, and only then does the sheet close.
    function stepBack() {
        if (operationBusy) refuseWhileBusy();
        else if (sub) goBack();
        else closePage();
    }
    focus: true
    Keys.onEscapePressed: stepBack()
    Keys.onBackPressed: stepBack()
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Left && (event.modifiers & Qt.AltModifier) && view.sub) {
            view.goBack();
            event.accepted = true;
        }
    }
    MaterialSurface {
        theme: view.theme
        surfaceRole: "panel"
        preserveContentColor: !view.full
        objectName: "sheetBackdropPaint"
        anchors.fill: parent
        color: view.full ? view.theme.surfaceColor(false, "panel")
                         : Qt.rgba(view.theme.ink.r, view.theme.ink.g, view.theme.ink.b, 0.24)
        opacity: view.full ? view.sharedContentOpacity : view.backdropOpacity
        transform: Translate { y: view.full ? view.motionOffset + view.dragY : 0 }
        radius: view.theme.roundedEdges ? view.theme.edgeRadius : 0
        antialiasing: radius > 0
        // Only a tap closes: a scroll or drag that starts beside the sheet does not.
        MouseArea {
            objectName: "sheetBackdrop"
            anchors.fill: parent
            property point start
            property bool moved: false
            onPressed: mouse => { start = Qt.point(mouse.x, mouse.y); moved = false; }
            onPositionChanged: mouse => {
                if (Math.hypot(mouse.x - start.x, mouse.y - start.y) > Qt.styleHints.startDragDistance) moved = true;
            }
            onClicked: if (!moved) view.closePage()
        }
    }
    // Explicit local touch target in unused backdrop space. It does not
    // overlap a page, grip, or scrolling control. Full/narrow screens keep
    // their original input policy. Physical input is independent of motion.
    Rectangle {
        id: pairPad
        objectName: "sheetPairPad"
        readonly property bool triple: motion.resolved.sheetContactMode==="three"
        readonly property bool corner: motion.resolved.sheetContactMode==="corner"
        readonly property var placement: Gesture.contactPadGeometry(view.width,view.height,panel.x,panel.width,view.inset,corner)
        readonly property bool useLeft: placement.left
        readonly property real sensitivity: corner ? motion.resolved.sheetCornerSensitivity
            : triple ? motion.resolved.sheetThreeSensitivity : motion.resolved.sheetPairSensitivity
        onSensitivityChanged: abort()
        readonly property string inAction: corner ? "auto" : triple ? motion.resolved.sheetThreeLeftAction : motion.resolved.sheetPinchInAction
        readonly property string outAction: corner ? motion.resolved.sheetCornerAction : triple ? motion.resolved.sheetThreeRightAction : motion.resolved.sheetPinchOutAction
        function available(action) {
            return action==="close" || (action==="back" && view.sub)
                || (["apps","windows","controls"].includes(action) && view.shown!==action);
        }
        readonly property bool inAvailable: available(inAction)
        readonly property bool outAvailable: !triple && !corner && outAction==="apps" ? true : available(outAction)
        function actionLabel(action) {
            return ({close:"닫기",back:"뒤로가기",apps:"앱 보관함",windows:"열린 창",controls:"제어 센터"})[action] || "";
        }
        function dispatch(action) {
            if(!available(action) && !(!triple && !corner && action==="apps")) return;
            if(action==="close") view.closePage();
            else if(action==="back") view.goBack(false);
            else if(["apps","windows","controls"].includes(action)) view.stateModel.openPage(action);
        }
        property var session: Gesture.pairIdle()
        readonly property int candidate: session.candidate
        readonly property bool engaged: session.stage !== "idle" && session.stage !== "blocked"
        readonly property bool ready: visible && view.gesturesEnabled && !view.closing
            && !view.operationBusy && !view.dragging
        width: placement.width
        height: placement.height
        x: placement.x
        y: placement.y
        visible: view.gesturesEnabled && !view.full && !view.closing && !view.dragging
            && !view.presentationAnimating && !horizontalRebound.running && !verticalRebound.running
            && !panelWidthMotion.running && !panelHeightMotion.running && !pageMotion.running
            && placement.available && (inAvailable || outAvailable)
        radius: 20
        color: view.theme.card
        border.width: 1
        border.color: candidate !== 0 ? view.theme.berry : view.theme.tint
        Accessible.ignored: true
        function abort() {
            session = (engaged || session.stage==="blocked") ? Gesture.pairBlocked() : Gesture.pairIdle();
        }
        // Qt cancellation terminates ownership of all points, unlike a
        // policy edit during a held gesture which must quarantine contacts.
        function resetContactSession() {
            session = Gesture.pairIdle();
        }
        function update(points) {
            if (!ready) {
                // A terminal empty update may arrive after disable. It
                // cannot commit an action and must retire the old sequence.
                session = points.length ? Gesture.pairBlocked() : Gesture.pairIdle();
                return;
            }
            const contacts=Array.from(points,p=>({id:p.pointId,x:p.x,y:p.y}));
            const next=corner ? Gesture.cornerUpdate(session,contacts,useLeft?1:-1,width,height,sensitivity)
                : triple ? Gesture.tripleUpdate(session,contacts,sensitivity) : Gesture.pairUpdate(session,contacts,sensitivity);
            session=next;
            if(next.action<0 && inAvailable) dispatch(inAction);
            else if(next.action>0 && outAvailable) dispatch(outAction);
        }
        onReadyChanged: if (!ready) abort()
        onWidthChanged: abort()
        onXChanged: abort()
        onYChanged: abort()
        onTripleChanged: abort()
        onCornerChanged: abort()
        onHeightChanged: abort()
        onUseLeftChanged: abort()
        onInActionChanged: abort()
        onOutActionChanged: abort()
        onInAvailableChanged: abort()
        onOutAvailableChanged: abort()
        Column {
            anchors.centerIn: parent
            width: parent.width - 20
            spacing: 7
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: pairPad.corner ? (pairPad.useLeft?"↗ 모서리":"↖ 모서리") : pairPad.triple ? "세 손가락 제스처" : "두 손가락 제스처"
                color: view.theme.ink
                font.family: view.theme.fontFamily
                font.pixelSize: view.theme.typeScale.control
                font.weight: Font.DemiBold
            }
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: (pairPad.inAvailable ? (pairPad.triple?"왼쪽 · ":"오므리기 · ")+pairPad.actionLabel(pairPad.inAction) : "")
                    + (pairPad.inAvailable && pairPad.outAvailable ? "\n" : "")
                    + (pairPad.outAvailable ? (pairPad.corner?"":pairPad.triple?"오른쪽 · ":"벌리기 · ")+pairPad.actionLabel(pairPad.outAction) : "")
                color: view.theme.secondary
                font.family: view.theme.fontFamily
                font.pixelSize: view.theme.typeScale.caption
            }
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: (pairPad.candidate < 0 && pairPad.inAvailable) || (pairPad.candidate > 0 && pairPad.outAvailable)
                    ? (pairPad.corner?"놓아 실행":"모든 손가락을 놓아 실행") : (pairPad.corner?"안쪽 위로":pairPad.triple?"세 손가락을 함께 이동":"두 손가락을 함께 이동")
                color: view.theme.berry
                font.family: view.theme.fontFamily
                font.pixelSize: view.theme.typeScale.caption
            }
        }
        // Keep mouse clicks transparent. Touch is explicitly owned by this
        // pad, so a single tap inside it cannot trigger the backdrop close.
        MultiPointTouchArea {
            objectName: "sheetContactTouchArea"
            anchors.fill: parent
            enabled: pairPad.ready
            mouseEnabled: false
            minimumTouchPoints: 1
            onTouchUpdated: points => pairPad.update(points)
            onCanceled: points => pairPad.resetContactSession()
            onEnabledChanged: if (!enabled) pairPad.resetContactSession()
        }
    }
    // A painted surface connects the caller to the actual panel without
    // cloning the interactive button, taking a texture snapshot or changing
    // the native hit mask. Inaccessible source geometry uses normal entry.
    Rectangle {
        objectName: "sheetSharedElement"
        z: 3
        visible: view.sharedAnimating && view.sharedAvailable && view.sharedPose.shellOpacity > 0
        enabled: false
        Accessible.ignored: true
        x: view.sharedPose.x
        y: view.sharedPose.y
        width: view.sharedPose.width
        height: view.sharedPose.height
        radius: view.sharedPose.radius
        color: typeof view.theme.surfaceColor === "function"
            ? view.theme.surfaceColor(false, "panel") : view.stateModel.panelColor
        opacity: view.sharedPose.shellOpacity
        antialiasing: true
    }
    // Draw the previous page behind the moving sheet, without a hit target
    // or navigation signals. Allocate only during a gesture/its cancellation.
    Rectangle {
        id: backPreview
        objectName: "sheetPredictiveDestination"
        visible: view.predictiveVisible
        enabled: false
        Accessible.ignored: true
        x: panel.x - view.paintedDragX + view.previewPose.shift
        y: panel.y - view.dragY
        width: panel.width
        height: panel.height
        radius: panel.radius
        color: view.stateModel.panelColor
        opacity: view.previewPose.opacity
        scale: view.previewPose.scale
        transformOrigin: Item.Left
        clip: true
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: view.pad
            spacing: 16
            Text {
                Layout.fillWidth: true
                text: view.previewPage === "appearance" ? "모양과 움직임" : Qt.formatTime(view.stateModel.clock.date, "HH:mm")
                color: view.theme.ink
                font.family: view.theme.fontFamily
                font.pixelSize: view.previewPage === "appearance" ? 24 : 40
                font.weight: Font.Bold
                elide: Text.ElideRight
            }
            Loader {
                id: backPreviewLoader
                objectName: "sheetPredictivePage"
                Layout.fillWidth: true
                Layout.fillHeight: true
                active: view.previewPage !== "" && view.predictiveEnabled
                sourceComponent: view.previewPage === "appearance" ? previewAppearance : controlsPage
            }
        }
    }
    Component {
        id: previewAppearance
        Item {
            implicitHeight: previewSettings.implicitHeight
            FocusScrollView {
                id: previewScroll
                anchors.fill: parent
                contentHeight: previewSettings.implicitHeight
                AppearanceSettings {
                    id: previewSettings
                    width: previewScroll.availableWidth
                    theme: view.theme
                    notificationState: view.stateModel.notificationState || null
                    selectedSection: view.stateModel.appearanceSection
                    blurAvailable: view.stateModel.blurAvailable === true
                    // No handlers: this is only a visual destination.
                }
            }
        }
    }
    MaterialSurface {
        id: panel
        theme: view.theme
        surfaceRole: "panel"
        holdFinishRaster: (view.chipMorph && view.chipProgress < 1) || panelWidthMotion.running || panelHeightMotion.running
        readonly property real available: Reach.availableHeight(view.width, view.height, view.inset,
            view.reachable ? view.reachHand : "off", view.shown,
            view.reachable && view.width < view.height ? layout.Layout.minimumHeight + 2 * view.pad : 0)
        readonly property real targetWidth: view.full ? Math.min(1120, view.width)
             : Math.min(view.shown === "motion" ? 960 : view.shown === "settings" ? 600
                 : view.wide ? 780 : view.quick ? 400 : 760, Math.max(1, view.width - 2 * view.inset))
        readonly property real targetHeight: view.full ? view.height
              : Math.min(available, layout.implicitHeight + 2 * view.pad)
        property real layoutWidth: targetWidth
        property real layoutHeight: targetHeight
        readonly property real targetX: Reach.horizontal(view.width, layoutWidth, view.inset,
            view.reachable ? view.reachHand : "off", view.quick ? view.width - layoutWidth - view.inset : view.leading ? view.inset
                : Math.round((view.width - layoutWidth) / 2))
        readonly property real targetY: view.full ? 0 : view.fromTop ? view.inset : view.height - layoutHeight - view.inset
        readonly property real targetRadius: view.full ? 0 : Math.min(Catalog.roleRadius(view.theme,"panel",
            view.theme.surfaceRoundness ?? view.theme.radius ?? 16) + view.pad, layoutWidth / 2, layoutHeight / 2)
        readonly property var chipPose: Motion.sharedElementPose(view.sharedSourceRect,
            Qt.rect(targetX, targetY, layoutWidth, layoutHeight), view.sharedSourceRadius, targetRadius, view.chipProgress, 1)
        x: (view.chipMorph ? chipPose.x : targetX + view.motionOffsetX) + view.paintedDragX
        y: (view.chipMorph ? chipPose.y + (view.fromTop ? 1 : -1) * view.chipOvershoot * 40 : targetY + view.motionOffset) + view.dragY
        width: view.chipMorph ? chipPose.width : layoutWidth
        height: view.chipMorph ? chipPose.height : layoutHeight
        radius: view.chipMorph ? chipPose.radius : targetRadius
        antialiasing: radius > 0
        glassEdge: !view.full
        color: view.full ? "transparent" : view.stateModel.panelColor
        glassStrength: view.full ? 0 : motion.resolved.surfaceGlass
        nativeBackdropBlur: view.stateModel.blurAvailable === true
        opacity: view.sharedContentOpacity
        // A sheet grows out of the edge it belongs to: the status chip or the dock.
        transformOrigin: view.reachable ? (view.reachHand === "left" ? Item.BottomLeft : Item.BottomRight)
            : view.quick ? Item.TopRight : view.leading ? Item.TopLeft : Item.Bottom
        scale: view.chipMorph ? 1 + view.chipOvershoot * 0.12 : view.full || view.reachable || !motion.spatial ? 1 : Math.min(1.06, sheetTransition.poseScale)
        // Moving between the control center and its settings resizes the same sheet.
        Behavior on layoutWidth {
            enabled: view.settled && (!view.chipMorph || view.chipProgress >= 1) && motion.spatial && !view.snappingMotion
            NumberAnimation {
                id: panelWidthMotion
                duration: motion.duration("settle")
                // Layout bounds stay monotonic even when the recipe is springy.
                easing.type: motion.easing("fade")
                easing.bezierCurve: motion.bezierCurve("fade")
            }
        }
        Behavior on layoutHeight {
            enabled: view.settled && (!view.chipMorph || view.chipProgress >= 1) && motion.spatial && !view.snappingMotion
            NumberAnimation {
                id: panelHeightMotion
                duration: motion.duration("settle")
                easing.type: motion.easing("fade")
                easing.bezierCurve: motion.bezierCurve("fade")
            }
        }
        Loader {
            id: panelShadow
            anchors.fill: parent
            active: !view.full
            z: -1
            sourceComponent: SurfaceShadow {
                objectName: "sheetGestureShadow"
                theme: view.theme
                dark: view.theme.isDark
                cornerRadius: view.panelRadius
                paddingDepth: motion.spatial && motion.resolved.gestureElevation > 0 ? 1.35 : 1
                // Moving between pages resizes the sheet; its shadow rides along.
                holdRaster: panel.holdFinishRaster
                depth: Motion.gestureShadowDepth(Math.hypot(view.dragY, view.paintedDragX),
                    88, motion.resolved.gestureElevation, motion.spatial)
                motionBlurStrength: motion.resolved.surfaceMotionBlur
                velocityX: gpuTrailAvailable ? sheetTransition.paintVelocity[0] + (backSwipe.active
                    ? motion.boundaryVelocity(view.horizontalResponse,backSwipe.visualVelocity)
                    : horizontalRebound.running ? horizontalRebound.velocities[0] || 0 : 0) : 0
                velocityY: gpuTrailAvailable ? sheetTransition.paintVelocity[1] + (gestureDeparture.running
                    ? gestureDeparture.velocities[0] || 0 : view.dismissGesture.active
                    ? view.dismissGesture.visualVelocity*view.verticalResponse.gain
                    : verticalRebound.running ? verticalRebound.velocities[0] || 0 : 0) : 0
            }
        }
        // Brief reflected light at the moving edge. Use the existing bounded
        // reveal; no new animation, raster, input region or layout geometry.
        Rectangle {
            objectName: "sheetArrivalRim"
            anchors.fill: parent
            anchors.margins: 1
            radius: Math.max(0, panel.radius - 1)
            color: "transparent"
            border.width: 1
            border.color: view.theme.isDark ? view.theme.ink : view.theme.paper
            antialiasing: true
            enabled: false
            Accessible.ignored: true
            readonly property real progress: Math.max(0, Math.min(1, view.backdropProgress))
            readonly property real gloss: panel.setting(panel.glossOverride,"glossStrength",60) / 100
            opacity: 0.48 * gloss * 4 * progress * (1 - progress) * panel.color.a
            visible: motion.spatial && !view.full && panel.width >= 4 && panel.height >= 4
                && view.theme.highContrast !== true
                && (view.theme.effectiveGraphicsQuality || view.theme.graphicsQuality) !== "simple"
                && opacity > 0.005
        }
        MouseArea { anchors.fill: parent }
        Item {
            id: viewport
            // Inset the rectangular content clip to stay inside the rounded corners.
            readonly property real clipInset: view.chipMorph ? (1 - Math.SQRT1_2) * panel.radius : 0
            anchors.fill: parent
            anchors.margins: clipInset
            clip: view.chipMorph && view.chipProgress < 1
        }
        ColumnLayout {
            id: layout
            parent: viewport
            x: view.pad - viewport.clipInset + (view.chipMorph && view.quick ? panel.width - panel.layoutWidth : 0)
            y: view.pad - viewport.clipInset
            width: Math.max(0, panel.layoutWidth - 2 * view.pad)
            height: Math.max(0, panel.layoutHeight - 2 * view.pad)
            transformOrigin: view.quick ? Item.TopRight : Item.TopLeft
            scale: view.chipMorph ? 0.92 + 0.08 * view.chipProgress : 1
            spacing: 16

            SheetHandle {
                id: upperGrip
                objectName: "sheetBottomGrip"
                theme: view.theme
                feedbackOffset: Qt.point(view.paintedDragX / panel.scale, view.dragY / panel.scale)
                direction: 1
                visible: !view.fromTop && !view.reachable && view.theme.touchGesturesEnabled !== false
                enabled: view.gesturesEnabled
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredHeight: implicitHeight
                Layout.topMargin: -8
                Layout.bottomMargin: -12
                onDismissed: view.dismissFromGrip()
            }

            // The control center is titled by the time, the other sheets by their name.
            RowLayout {
                visible: !view.full
                spacing: 8
                Layout.fillWidth: true
                TouchButton {
                    visible: view.sub && !view.reachable
                    theme: view.theme
                    Layout.preferredWidth: 48
                    Layout.leftMargin: -8
                    curve: 24
                    plain: true
                    symbol: "go-previous"
                    label: view.backPage === "appearance" ? "모양과 움직임으로 돌아가기"
                        : view.backPage === "weather" ? "날씨와 배경으로 돌아가기"
                        : view.backPage === "settings" ? qsTr("설정으로 돌아가기") : "제어 센터로 돌아가기"
                    onClicked: view.goBack()
                }
                Item {
                    id: titleArea
                    Layout.fillWidth: true
                    Layout.leftMargin: view.sub ? 0 : 4
                    implicitHeight: Math.max(48, titleColumn.implicitHeight)
                    SwipeGesture {
                        id: backSwipe
                        visualSmoothing: motion.resolved.gestureVelocitySmoothing
                        distanceSensitivity: motion.resolved.gestureDistanceSensitivity
                        flickSensitivity: motion.resolved.gestureFlickSensitivity
                        deviceFactors: motion.resolved.gestureDeviceFactors
                        holdDuration: motion.resolved.gestureHoldDuration
                        objectName: "sheetBackGesture"
                        anchors.fill: parent
                        z: 1
                        // The invisible input plane stays at rest while the panel follows the finger.
                        transform: Translate { x: -view.paintedDragX / panel.scale; y: -view.dragY / panel.scale }
                        enabled: view.gesturesEnabled && view.sub
                        axis: Qt.Horizontal
                        direction: 1
                        commitDistance: Math.min(100, panel.width * 0.25)
                        onCommitted: view.goBack(true)
                    }
                    GridLayout {
                        id: titleColumn
                        anchors.fill: parent
                        // Keep the date's full touch target. Stack only when
                        // the displayed time and localized date need the room.
                        readonly property bool inlineDate: view.shown === "controls" && view.stateModel.standaloneMode === true
                            && width >= sheetTitle.implicitWidth + dateButton.implicitWidth + columnSpacing
                        columns: inlineDate ? 2 : 1
                        columnSpacing: 8
                        rowSpacing: 6
                        Text {
                            id: sheetTitle
                            Layout.fillWidth: true
                            objectName: "sheetTitle"
                            transform: Translate { x: view.titleLagX; y: view.titleLagY }
                            text: view.shown === "controls" ? Qt.formatTime(view.stateModel.clock.date, "HH:mm")
                                : view.shown === "settings" ? qsTr("설정")
                                : view.shown === "motion" ? "모션 스튜디오" : view.shown === "app-lab" ? "앱 꾸미기 실험실"
                                : view.shown === "weather" ? "날씨와 배경" : view.shown === "wallpaper" ? "바탕화면" : view.shown === "nightlight" ? "야간 모드" : view.shown === "tools" ? "빠른 도구" : view.shown === "capture" ? "화면 캡처" : view.shown === "remote" ? "원격 데스크톱"
                                : view.wide ? "모양과 움직임" : view.shown === "notifications" ? "알림" : view.shown === "memo" ? "메모" : view.shown === "tasks" ? "할 일" : view.shown === "tips" ? "처음 쓰는 법" : view.shown === "shortcuts" ? "키보드 단축키"
                                : view.choosingPair ? "두 창 나란히" : "열린 창"
                            color: view.theme.ink
                            elide: Text.ElideRight
                            font.family: view.theme.fontFamily
                            font.variableAxes: view.theme.fontAxes(Font.Bold)
                            font.pixelSize: view.shown === "controls" ? 40 : 24
                            font.weight: Font.Bold
                            Accessible.role: Accessible.Heading
                        }
                        Button {
                            id: dateButton
                            visible: view.shown === "controls"
                            Layout.leftMargin: titleColumn.inlineDate ? 0 : -10
                            Layout.topMargin: titleColumn.inlineDate ? 0 : -6
                            leftPadding: 10
                            rightPadding: 10
                            implicitHeight: 48
                            focusPolicy: Qt.StrongFocus
                            text: Qt.locale("ko_KR").toString(view.stateModel.clock.date, "M월 d일 dddd")
                            Accessible.name: text + ", 달력 " + (view.stateModel.calendarOpen ? "접기" : "펼치기")
                            onClicked: view.stateModel.calendarOpen = !view.stateModel.calendarOpen
                            // The 48px target reaches up under the clock; the
                            // highlight is a slimmer pill so it never touches the digits.
                            background: Item {
                                Rectangle {
                                    objectName: "controlsDateHighlight"
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width
                                    height: Math.min(parent.height, 36)
                                    radius: height / 2
                                    border.width: dateButton.visualFocus ? 2 : 0
                                    border.color: view.theme.berry
                                    color: dateButton.down || dateButton.visualFocus ? view.theme.pressed
                                         : view.stateModel.calendarOpen ? view.theme.tint : dateButton.hovered ? view.theme.hover : "transparent"
                                }
                            }
                            contentItem: Text {
                                text: dateButton.text
                                verticalAlignment: Text.AlignVCenter
                                color: view.stateModel.calendarOpen ? view.theme.berry : view.theme.secondary
                                font.family: view.theme.fontFamily
                                font.variableAxes: view.theme.fontAxes(Font.Normal)
                                font.pixelSize: view.theme.typeScale.control
                            }
                        }
                    }
                }
                TouchButton {
                    objectName: "sheetCloseButton"
                    visible: !view.reachable
                    theme: view.theme
                    Layout.preferredWidth: 48
                    Layout.alignment: Qt.AlignTop
                    curve: 24
                    symbol: "window-close"
                    label: "닫기"
                    enabled: !view.operationBusy
                    onClicked: view.closePage()
                }
            }
            Loader {
                id: pageLoader
                objectName: "sheetPage"
                // The page the current item was built for; `shown` moves first.
                property string itemPage: ""
                onLoaded: {
                    itemPage = view.shown;
                    Qt.callLater(view.restoreFocusOrigin);
                    Qt.callLater(view.consumeSettingTarget);
                }
                Layout.fillWidth: true
                Layout.fillHeight: true
                opacity: pageMotion.fadeAmount
                transform: [
                    Scale {
                        origin.x: view.navigationDirection > 0 ? 0 : pageLoader.width
                        origin.y: pageLoader.height / 2
                        xScale: view.pageScale
                        yScale: view.pageScale
                    },
                    Translate { x: view.positionalMotion ? view.pageOffset : 0 }
                ]
                MotionTransition {
                    id: pageMotion
                    style: motion
                    animateOnCompleted: false
                    entryX: motion.spatial ? view.navigationDirection * motion.travel * 2 : 0
                    entryY: 0
                    entryScale: motion.spatial ? 0.96 : 1
                }
                // Test `shown` itself: `full` and `wide` can still describe the last
                // page here, which briefly built the wrong one.
                sourceComponent: view.shown === "apps" ? appsPage : view.shown === "controls" ? controlsPage
                               : view.shown === "settings" ? settingsPage
                               : view.shown === "motion" ? motionPage : view.shown === "app-lab" ? appLabPage
                               : view.shown === "weather" ? weatherPage : view.shown === "wallpaper" ? wallpaperPage : view.shown === "nightlight" ? nightLightPage : view.shown === "tools" ? toolsPage
                               : view.shown === "capture" ? capturePage : view.shown === "remote" ? remotePage : view.shown === "appearance" ? appearancePage : view.shown === "notifications" ? notificationsPage
                               : view.shown === "memo" ? memoPage : view.shown === "tasks" ? tasksPage : view.shown === "tips" ? tipsPage
                               : view.shown === "shortcuts" ? shortcutsPage : windowsPage
                Component { id: appsPage; Launcher { stateModel: view.stateModel } }
                Component {
                    id: controlsPage
                    Controls {
                        stateModel: view.stateModel
                        compactMode: view.stateModel.standaloneMode === true
                        onSettingsRequested: view.stateModel.openPage("settings")
                    }
                }
                // A separate loader destination resets scroll, disclosures and
                // pending confirmations on every switch between these sheets.
                Component {
                    id: settingsPage
                    Controls { stateModel: view.stateModel; settingsMode: true }
                }
                Component { id: windowsPage; Windows { stateModel: view.stateModel } }
                Component { id: notificationsPage; Notifications { stateModel: view.stateModel } }
                Component { id: memoPage; Memo { stateModel: view.stateModel } }
                Component { id: tipsPage; Tips { stateModel: view.stateModel } }
                Component { id: shortcutsPage; ShortcutGuide { stateModel: view.stateModel } }
                Component { id: motionPage; MotionSettings { theme: view.theme } }
                Component {
                    id: appLabPage
                    Item {
                        implicitHeight: laboratory.implicitHeight
                        FocusScrollView {
                            id: laboratoryScroll
                            anchors.fill: parent
                            AppLab { id: laboratory; width: laboratoryScroll.availableWidth; theme: view.theme; lab: view.stateModel.appLab }
                        }
                    }
                }
                Component {
                    id: weatherPage
                    Item {
                        implicitHeight: settings.implicitHeight
                        FocusScrollView {
                            id: weatherScroll
                            anchors.fill: parent
                            WeatherSettings {
                                id: settings
                                width: weatherScroll.availableWidth
                                theme: view.theme
                                weather: view.stateModel.weather
                                // A standalone session has no Plasma wallpaper module: the
                                // shell draws the wallpaper and owns its settings page.
                                onOpenWallpaperSettings: {
                                    if (view.stateModel.standaloneMode === true) view.stateModel.openPage("wallpaper");
                                    else Quickshell.execDetached(["systemsettings", "kcm_wallpaper"]);
                                }
                                // Standalone: the shell's own lock settings live on the wallpaper page.
                                onOpenLockScreenSettings: {
                                    if (view.stateModel.standaloneMode === true) view.stateModel.openPage("wallpaper");
                                    else Quickshell.execDetached(["systemsettings", "kcm_screenlocker"]);
                                }
                            }
                        }
                    }
                }
                Component {
                    id: wallpaperPage
                    Item {
                        implicitHeight: wallpaperColumn.implicitHeight
                        FocusScrollView {
                            id: wallpaperScroll
                            anchors.fill: parent
                            ColumnLayout {
                                id: wallpaperColumn
                                width: wallpaperScroll.availableWidth
                                spacing: 28
                                StandaloneUi.NativeWallpaperSettings {
                                    id: wallpaperSettings
                                    Layout.fillWidth: true
                                    theme: view.theme
                                    weather: view.stateModel.weather || null
                                    picking: view.stateModel.wallpaperPicking === true
                                    pickerMessage: view.stateModel.wallpaperPickerMessage || ""
                                    onPickMedia: if (typeof view.stateModel.pickWallpaperMedia === "function") view.stateModel.pickWallpaperMedia()
                                }
                                // Standalone only: the lock provider and its preview.
                                Loader {
                                    objectName: "lockScreenSettings"
                                    Layout.fillWidth: true
                                    active: !!view.stateModel.lockRouter
                                    visible: active
                                    sourceComponent: StandaloneUi.LockScreenSettings {
                                        theme: view.theme
                                        weather: view.stateModel.weather || null
                                        lockRouter: view.stateModel.lockRouter || null
                                    }
                                }
                            }
                        }
                    }
                }
                Component {
                    id: nightLightPage
                    Item {
                        implicitHeight: nightLightSettings.implicitHeight
                        FocusScrollView {
                            id: nightLightScroll
                            anchors.fill: parent
                            StandaloneUi.NightLightSettings {
                                id: nightLightSettings
                                width: nightLightScroll.availableWidth
                                theme: view.theme
                                nightLight: view.stateModel.nightLight || null
                                onOpenWeatherSettings: view.stateModel.openPage("weather")
                            }
                        }
                    }
                }
                Component {
                    id: tasksPage
                    Item {
                        implicitHeight: tasks.implicitHeight
                        FocusScrollView {
                            id: tasksScroll
                            anchors.fill: parent
                            TasksWidget {
                                id: tasks
                                width: tasksScroll.availableWidth
                                theme: view.theme
                                draftKey: view.stateModel.targetScreen ? String(view.stateModel.targetScreen.name || "") : ""
                            }
                        }
                    }
                }
                Component { id: toolsPage; ToolsPanel { stateModel: view.stateModel } }
                Component { id: capturePage; CapturePanel { theme: view.theme; stateModel: view.stateModel; clock: view.stateModel.clock; captureState: view.stateModel.captureTool; requestingOutput: view.stateModel.targetScreen ? String(view.stateModel.targetScreen.name) : "" } }
                Component { id: remotePage; RemotePanel { theme: view.theme; remoteState: view.stateModel.remoteTool } }
                Component {
                    id: appearancePage
                    Item {
                        implicitHeight: appearance.implicitHeight
                        FocusScrollView {
                            id: appearanceScroll
                            anchors.fill: parent
                            contentHeight: appearance.implicitHeight
                            AppearanceSettings {
                                id: appearance
                                width: appearanceScroll.availableWidth
                                theme: view.theme
                                notificationState: view.stateModel.notificationState || null
                                selectedSection: view.stateModel.appearanceSection
                                onSelectedSectionChanged: {
                                    view.stateModel.appearanceSection = selectedSection;
                                    appearanceScroll.scrollToTop();
                                }
                                onOpenMotionSettings: view.stateModel.openPage("motion")
                                blurAvailable: view.stateModel.blurAvailable === true
                                onSwitchNotifier: toShell => view.stateModel.switchNotifier(toShell)
                            }
                        }
                    }
                }
            }
            Text {
                objectName: "sheetStatusMessage"
                Layout.fillWidth: true
                visible: text !== "" && !view.full
                text: view.refusalMessage || view.stateModel.actionMessage || view.theme.settingsMessage || view.stateModel.deviceMessage || ""
                Accessible.role: Accessible.StaticText
                Accessible.name: text
                textFormat: Text.PlainText
                color: view.theme.berry
                font.family: view.theme.fontFamily
                font.variableAxes: view.theme.fontAxes(Font.Normal)
                font.pixelSize: view.theme.typeScale.control
                wrapMode: Text.Wrap
            }
            RowLayout {
                objectName: "sheetReachActions"
                visible: view.reachable
                Layout.fillWidth: true
                spacing: 8
                layoutDirection: view.reachHand === "left" ? Qt.LeftToRight : Qt.RightToLeft
                TouchButton {
                    objectName: "reachCloseButton"
                    theme: view.theme
                    Layout.preferredWidth: 48
                    Layout.preferredHeight: 48
                    symbol: "window-close"
                    label: "닫기"
                    enabled: !view.operationBusy
                    onClicked: view.closePage()
                }
                TouchButton {
                    objectName: "reachBackButton"
                    visible: view.sub
                    theme: view.theme
                    Layout.preferredWidth: 48
                    Layout.preferredHeight: 48
                    symbol: "go-previous"
                    label: "뒤로"
                    enabled: !view.operationBusy
                    onClicked: view.goBack()
                }
                Item { Layout.fillWidth: true }
            }
            SheetHandle {
                id: lowerGrip
                objectName: "sheetTopGrip"
                theme: view.theme
                feedbackOffset: Qt.point(view.paintedDragX / panel.scale, view.dragY / panel.scale)
                direction: view.reachable ? 1 : -1
                visible: (view.fromTop || view.reachable) && view.theme.touchGesturesEnabled !== false
                enabled: view.gesturesEnabled
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredHeight: implicitHeight
                Layout.topMargin: -12
                Layout.bottomMargin: -8
                onDismissed: view.dismissFromGrip()
            }
        }
    }
}
