pragma ComponentBehavior: Bound
import QtQuick
import "ThemeCatalog.js" as Catalog
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Services.Notifications
import "icons/Fluent.js" as Fluent
import "NotificationPolicy.js" as Policy
import "NotificationPresentation.js" as Presentation
import "motion.js" as Motion

// The hit area stays still while the painted card follows the finger.
FocusScope {
    id: card
    required property var theme
    required property var center
    required property var note
    property bool floating: false
    // Only history rows opt in; transient popup geometry stays unchanged.
    property bool historyCopyEnabled: false
    property bool historyReadEnabled: false
    property double actionGeneration: 0
    readonly property bool historySurfaceFocused: !floating && visual.activeFocus
    function focusHistorySurface() {
        if (floating || !readingAvailable || dismissing || activationBlocked || swipe.active || !note) return false;
        visual.forceActiveFocus(Qt.TabFocusReason);
        return visual.activeFocus;
    }
    // Keep the same delivery identity used for bulk acknowledgement. Never
    // mark a replacement or a recycled notification ID from an older press.
    readonly property string historyReadState: historyReadEnabled && !floating && center
        ? Presentation.deliveryState(note, center.arrivalOrder, center.readOrder,
            !!center.list && center.list.includes(note)) : "unknown"
    readonly property var historyReadTarget: historyReadState === "unread"
        && typeof center.markRead === "function"
        ? Presentation.actionTarget(Policy.clearTargets([{key: Policy.noteKey(note), app: note.appName || "", note: note}],
                              "", center.arrivalOrder)[0], actionGeneration) : null
    function markHistoryRead(target) {
        if (!readingAvailable || !historyReadTarget || dismissing || activationBlocked || swipe.active
                || !Presentation.samePresentation(target, historyReadTarget)
                || !Policy.sameClearTarget(target, historyReadTarget)) return false;
        // The button disappears after acknowledgement. Leave focus on the
        // card; the unread-only list restores it to its filter on removal.
        if (markOneRead.activeFocus) visual.forceActiveFocus(Qt.TabFocusReason);
        center.markRead([target]);
        return true;
    }
    readonly property var historyUnreadTarget: historyReadEnabled && !floating && note
        && center && typeof center.markUnread === "function" && center.readOrder != null
        && center.list && center.list.includes(note)
        && Policy.isRead(note, center.arrivalOrder, center.readOrder)
        ? Presentation.actionTarget(Policy.clearTargets([{key: Policy.noteKey(note), app: note.appName || "", note: note}],
                              "", center.arrivalOrder)[0], actionGeneration) : null
    function markHistoryUnread(target) {
        if (!readingAvailable || !historyUnreadTarget || dismissing || activationBlocked || swipe.active
                || !Presentation.samePresentation(target, historyUnreadTarget)
                || !Policy.sameClearTarget(target, historyUnreadTarget)) return false;
        if (markOneUnread.activeFocus) visual.forceActiveFocus(Qt.TabFocusReason);
        return center.markUnread([target]) === true;
    }
    // Lock-screen privacy (NotifyCenter.contentHidden): only the app name and
    // a generic line; no summary, body, sender image, action labels or copy.
    readonly property bool contentHidden: !!center && center.contentHidden === true
    readonly property string summaryText: contentHidden ? Policy.lockedSummary : center.clean(note.summary)
    readonly property string bodyTextValue: contentHidden ? "" : center.clean(note.body)
    onContentHiddenChanged: {
        resetCopyFeedback();
        resetBodySession();
    }
    readonly property string copyableText: historyCopyEnabled && !floating ? Policy.presentedCopyText(note, contentHidden) : ""
    property bool copied: false
    function resetCopyFeedback() {
        copied = false;
        if (copyFeedback) copyFeedback.stop();
    }
    onCopyableTextChanged: resetCopyFeedback()
    onVisibleChanged: if (!visible) {
        resetCopyFeedback();
        invalidateBodyIntent();
    }
    function copyContents(expected) {
        if (!deliveryAllowed(expected) || !historyCopyEnabled || floating || !copyableText
                || !center || !center.list || !center.list.includes(note)) return false;
        Quickshell.clipboardText = copyableText;
        copied = true;
        copyFeedback.restart();
        return true;
    }
    Timer {
        id: copyFeedback
        interval: 2000
        onTriggered: card.copied = false
    }
    // Popup owners pause the reading window while the card is clipped or scrolling.
    property bool expiryPaused: false
    // NotifyCenter advances the delivery revision even when replaces_id keeps
    // the same object and the stack deliberately keeps its delegate.
    readonly property double presentationRevision: center && center.arrivalOrder && note
        ? Number(center.arrivalOrder[note.id] || 0) : 0
    onPresentationRevisionChanged: {
        resetCopyFeedback();
        resetBodySession();
        refreshReadingWindow();
    }
    // Expansion is a reading affordance, not a gesture or activation.
    // Keep it independent of motion preferences and bound the visible text.
    property bool bodyExpanded: false
    property real collapsedBodyHeight: 0
    readonly property real bodyMotionAmount: moving ? notificationMotion.resolved.notificationExpandReveal : 0
    readonly property real bodyReveal: 1 - bodyMotionAmount * (1 - Math.max(0, Math.min(1, bodyPose.reveal)))
    readonly property bool expandingBody: bodyPose.running
    readonly property bool canExpandBody: bodyExpanded || bodyText.truncated
    property double bodyGeneration: 0
    function invalidateBodyIntent() {
        bodyGeneration += 1;
        if (bodyPose) bodyPose.settle();
    }
    function resetBodySession() {
        invalidateBodyIntent();
        // Focus belongs to the live card, not the old delivery's expansion
        // action (which may disappear when the replacement is short).
        if (expandBody && expandBody.activeFocus && visual && visible && enabled)
            visual.forceActiveFocus(Qt.TabFocusReason);
        bodyExpanded = false;
        collapsedBodyHeight = 0;
    }
    function bodyIntent() {
        return {generation: bodyGeneration, delivery: deliveryTarget(), expanded: bodyExpanded};
    }
    function toggleBody(expected) {
        if (!readingAvailable || !canExpandBody || !deliveryAllowed(expected ? expected.delivery : undefined)
                || (expected && (expected.generation !== bodyGeneration || expected.expanded !== bodyExpanded))) return false;
        bodyGeneration += 1;
        if (!bodyExpanded) collapsedBodyHeight = bodyText.implicitHeight;
        bodyExpanded = !bodyExpanded;
        // Keep layout at its final size, but carry the text's current painted
        // pose and derivative if the user reverses a still-running reveal.
        if (bodyMotionAmount > 0) bodyPose.replayContinuous();
        else bodyPose.settle();
        return true;
    }
    onNoteChanged: {
        resetCopyFeedback();
        resetBodySession();
    }
    onReadingAvailableChanged: if (!readingAvailable) {
        actionGeneration = actionGeneration >= Number.MAX_SAFE_INTEGER ? 0 : actionGeneration + 1;
        swipeTarget = null;
        resetCopyFeedback();
        invalidateBodyIntent();
        if (swipe) swipe.cancel();
    }
    // Shown after the app name in the list, such as "3분 전".
    property string when: ""
    signal closeRequested()
    signal activated()
    // The owner decides whether to hide a popup or dismiss a history entry.
    signal swiped()
    signal expired()

    readonly property string icon: contentHidden ? center.iconFor(note, true) : center.iconFor(note)
    // Whether a tap opens something in the app ("default" action).
    readonly property bool hasDefaultAction: !!note && !!note.actions
        && Array.from(note.actions).some(action => action && action.identifier === "default")
    // A transient notification is never kept in the history, so a swipe only closes it.
    readonly property bool keepsInHistory: floating && !(note && note.transient === true)
    readonly property bool critical: note.urgency === NotificationUrgency.Critical
    readonly property bool hovered: hover.hovered
    MotionStyle {
        id: notificationMotion
        theme: card.theme
        channel: "notifications"
        onSignatureChanged: if (card.motionReady) card.finishMotion()
    }
    readonly property bool moving: notificationMotion.spatial
    readonly property bool interacting: contact.active || swipe.pressed || swipe.active || hover.hovered || card.activeFocus
    readonly property bool readingAvailable: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property string popupReadingState: Presentation.readingWindow(floating, critical,
        expiry ? expiry.interval : -1, readingAvailable, expiryPaused || interacting || bodyExpanded,
        arriving || returning || expandingBody || (expiryRecovery && expiryRecovery.running), dismissing)
    readonly property string popupReadingDescription: Presentation.readingDescription(popupReadingState)
    readonly property var dragResponse: notificationMotion.dragResponse(swipe.translation, swipe.effectiveCommitDistance, gestureStartOffset)
    readonly property real liveOffset: dragResponse.offset
    readonly property real dragOffset: moving ? (swipe.active ? liveOffset : restingOffset) : 0
    readonly property real paintedVelocity: swipe.active ? swipe.visualVelocity * dragResponse.gain
        : dismissing && departurePlan ? Motion.samplePlanVelocity(departurePlan, departurePhase * departurePlan.duration)
        : rebound.running && rebound.velocities.length ? rebound.velocities[0] : 0
    readonly property var dragShape: notificationMotion.gestureShape(dragOffset, swipe.effectiveCommitDistance, paintedVelocity)
    readonly property real iconLag: notificationMotion.layerLag(dragOffset, paintedVelocity, 5)
    readonly property point entranceOffset: Qt.point(notificationMotion.entryX * (1 - entranceProgress), notificationMotion.entryY * (1 - entranceProgress))
    readonly property real swipeProgress: Math.min(1, Math.abs(dragOffset) / swipe.effectiveCommitDistance)
    // Action intent belongs to the recognizer, not the decorative position.
    // This also works with reduced motion, a flick, and an optional hold.
    readonly property string swipeAction: keepsInHistory ? "보관" : floating ? "닫기" : "지우기"
    readonly property bool swipeReady: swipe.active && swipe.releaseCandidate !== 0
    readonly property string swipeFeedback: !swipe.active ? swipeAction
        : swipeReady ? "놓아 " + swipeAction
        : swipe.awaitingHold ? "잠시 유지" : "밀어 " + swipeAction
    property real restingOffset: 0
    property real layoutY: 0
    property real stackOffsetY: 0
    property real gestureStartOffset: 0
    property var departurePlan: null
    property real departurePhase: 0
    onDeparturePhaseChanged: if (departurePlan)
        restingOffset = Motion.samplePlan(departurePlan, departurePhase * departurePlan.duration)
    property real dismissalOpacity: 1
    property real dismissalY: 0
    property real dismissalScale: 1
    property string dismissalReason: "swipe"
    property bool dismissing: false
    property bool activationBlocked: false
    property bool motionReady: false
    property bool layoutReady: false
    property bool dismissalReported: false
    property real entranceProgress: 1
    property real entranceOpacity: 1
    readonly property bool arriving: arrivalMove.running || arrivalFade.running
    readonly property bool returning: rebound.running
    Component.onCompleted: {
        layoutY = y;
        motionReady = true;
        firstLayout.start();
        if (floating) startEntrance();
    }
    onYChanged: {
        if (motionReady && layoutReady) {
            restack.stop();
            // Scrolling changes the view's content position, not a delegate's y.
            // History rows get a cancellable reflow. Popup windows resize their
            // mask immediately, so their stack uses the final layout directly.
            if (moving && !floating && !interacting && !dismissing) {
                stackOffsetY = Math.max(-height * 2, Math.min(height * 2, stackOffsetY + layoutY - y));
                restack.restart();
            } else stackOffsetY = 0;
        }
        layoutY = y;
    }
    onInteractingChanged: if (interacting) { finishEntrance(); finishRestack(); }
    // Not Qt.callLater: a card replaced or expired in the same turn is gone
    // before the call runs, and a closure would then read a dead context.
    Timer {
        id: firstLayout
        interval: 0
        onTriggered: { card.layoutY = card.y; card.layoutReady = true; }
    }

    function finishRestack() { restack.stop(); stackOffsetY = 0; }

    function finishEntrance() {
        arrivalMove.stop();
        arrivalFade.stop();
        entranceProgress = 1;
        entranceOpacity = 1;
    }
    function startEntrance() {
        finishEntrance();
        if (notificationMotion.spatial && (notificationMotion.entryX !== 0 || notificationMotion.entryY !== 0 || notificationMotion.entryScale !== 1)) {
            entranceProgress = 0;
            arrivalMove.restart();
        }
        if (notificationMotion.fade) {
            entranceOpacity = notificationMotion.entryOpacity;
            arrivalFade.restart();
        }
    }
    function finishDismissal() {
        if (dismissalReported) return;
        dismissalReported = true;
        if (dismissalReason === "expired") expired();
        else if (dismissalReason === "close") closeRequested();
        else swiped();
    }
    function refreshReadingWindow() {
        if (!card.floating || !card.motionReady || card.presentationRevision <= 0) return;
        if (card.dismissing) {
            // A user swipe is explicit. Only an automatic exit of the previous
            // presentation can be interrupted by the new content.
            if (card.dismissalReason !== "expired" || card.dismissalReported) return;
            const velocity = card.paintedVelocity;
            departure.stop();
            card.departurePlan = null;
            expiryRecovery.restart();
            card.dismissing = false;
            card.returnToRest(velocity);
        } else if (expiry.running) {
            expiry.restart();
        }
        // While clipped, hovered, expanded or otherwise paused, the existing
        // running binding starts a fresh interval when reading is possible.
    }
    function finishMotion() {
        expiryRecovery.stop();
        // Cancel the old pointer session before settling the recipe. A held
        // notification must never be dismissed by lifting after a style change.
        swipe.cancel();
        releaseFallback.stop();
        // Preference changes settle the requested state, including an in-flight dismissal.
        finishEntrance();
        finishRestack();
        bodyPose.settle();
        rebound.stop();
        departure.stop();
        departurePlan = null;
        restingOffset = 0;
        gestureStartOffset = 0;
        dismissalY = 0;
        dismissalScale = 1;
        if (dismissing) finishDismissal();
        else dismissalOpacity = 1;
    }
    implicitHeight: content.implicitHeight + 28

    function defaultAction() {
        return note && note.actions ? Array.from(note.actions).find(action => action && action.identifier === "default") || null : null;
    }
    function deliveryTarget(action = null) {
        return Presentation.actionTarget(Policy.deliveryActionTarget(note, presentationRevision, action), actionGeneration);
    }
    function sameActionTarget(expected,current) {
        return Presentation.samePresentation(expected,current) && Policy.sameDeliveryActionTarget(expected,current);
    }
    function deliveryAllowed(expected, action = null) {
        if (!readingAvailable || !note || activationBlocked || dismissing || swipe.active) return false;
        // Production owners expose live lists. Standalone card previews and
        // tests without a tracked notification retain their local behavior.
        if (center && Array.isArray(center.tracked) && !center.tracked.includes(note)) return false;
        const current = deliveryTarget(action);
        return current !== null && (expected === undefined
            || sameActionTarget(expected, current));
    }
    function activate(expected) {
        // A hidden card opens nothing: the app would show what the card hides.
        if (contentHidden) return false;
        const main = defaultAction();
        if (!deliveryAllowed(expected, main)) return false;
        if (main) main.invoke();
        activated();
        return true;
    }
    function invokeAction(action, expected) {
        if (contentHidden || !action || !deliveryAllowed(expected, action)) return false;
        action.invoke();
        activated();
        return true;
    }
    function returnToRest(velocity) {
        if (dismissing || rebound.running) return;
        if (!moving) restingOffset = 0;
        else {
            rebound.start([notificationMotion.gesturePlan(restingOffset, 0, velocity || 0, "settle")]);
        }
    }
    function dismissWithSwipe(direction) {
        if (dismissing) return;
        expiryRecovery.stop();
        activationBlocked = true;
        dismissing = true;
        dismissalReason = "swipe";
        rebound.stop();
        finishEntrance();
        // A committed swipe keeps its direction; the recipe adds a gentle shrink.
        const destination = moving ? direction * (width + Math.abs(notificationMotion.exitX) + 24) : 0;
        prepareDeparture(destination, swipe.visualVelocity * dragResponse.gain, true);
        departureY.to = 0;
        departure.restart();
    }
    function prepareDeparture(destination, velocity, gesture) {
        departurePlan = null;
        departurePhase = 0;
        departurePlan = notificationMotion.gesturePlan(restingOffset, destination, velocity, "exit", gesture);
        if (departurePlan.duration === 0) restingOffset = destination;
    }
    function requestClose(expected) {
        if (!deliveryAllowed(expected)) return;
        activationBlocked = true;
        rebound.stop();
        dismissing = true;
        dismissalReason = "close";
        finishEntrance();
        prepareDeparture(notificationMotion.exitX, 0, false);
        departureY.to = notificationMotion.exitY;
        departure.restart();
    }
    // Timer delivery must use the same gate as running. Replacements, hiding,
    // a changed timeout or an interruption may invalidate a queued trigger.
    function requestAutomaticExpiry() {
        if (popupReadingState !== "reading") return false;
        expirePopup();
        return dismissing;
    }
    function expirePopup() {
        if (dismissing || interacting || expiryPaused || bodyExpanded || expiryRecovery.running) return;
        // Stop the return writer before starting a programmatic departure.
        rebound.stop();
        dismissing = true;
        dismissalReason = "expired";
        finishEntrance();
        prepareDeparture(notificationMotion.exitX, 0, false);
        departureY.to = notificationMotion.exitY;
        departure.restart();
    }

    // Expose the meaning of the gesture before it commits. Popups stay in history.
    Rectangle {
        anchors.fill: parent
        radius: visual.radius
        color: card.theme.tint
        opacity: Math.min(1, Math.abs(card.dragOffset) / 64) * card.dismissalOpacity
        visible: opacity > 0
        Accessible.ignored: true
        enabled: false
        Row {
            anchors.verticalCenter: parent.verticalCenter
            x: card.dragOffset >= 0 ? 18 : parent.width - width - 18
            spacing: 8
            ShellGlyph {
                anchors.verticalCenter: parent.verticalCenter
                width: 20
                height: 20
                theme: card.theme
                tone: card.theme.berry
                source: Fluent.urlFor(card.swipeReady ? "check" : card.keepsInHistory ? "notifications" : "window-close")
            }
            Text {
                objectName: "swipeHint"
                text: card.swipeFeedback
                color: card.theme.berry
                font.family: card.theme.fontFamily
                font.variableAxes: card.theme.fontAxes(Font.DemiBold)
                font.pixelSize: card.theme.typeScale.caption
            }
        }
    }

    MaterialSurface {
        id: visual
        theme: card.theme
        surfaceRole: "panel"
        objectName: "notificationSurface"
        x: card.dragOffset + card.entranceOffset.x
        y: card.entranceOffset.y + card.dismissalY + card.stackOffsetY
        scale: notificationMotion.spatial ? (notificationMotion.entryScale + (1 - notificationMotion.entryScale) * card.entranceProgress) * card.dismissalScale : 1
        transform: Scale {
            origin.x: visual.width / 2
            origin.y: visual.height / 2
            xScale: card.dragShape.along
            yScale: card.dragShape.cross
        }
        width: card.width
        height: card.height
        radius: Catalog.roleRadius(card.theme,"panel",typeof card.theme.surfaceRoundness === "number" ? card.theme.surfaceRoundness : 20)
        color: card.floating ? card.theme.paper : card.theme.card
        border.width: swipe.active && !card.moving ? 2 : 0
        border.color: swipe.releaseCandidate !== 0 ? card.theme.berry : card.theme.secondary
        opacity: card.entranceOpacity * card.dismissalOpacity * (notificationMotion.fade ? (1 - Math.min(0.32, Math.abs(card.dragOffset) / Math.max(1, width) * 0.4)) : 1)
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: [card.critical ? "중요 알림" : "",
            card.historyReadState === "read" ? "읽은 알림" : "",
            card.note.appName || "", card.when, card.summaryText, card.bodyTextValue].filter(Boolean).join(". ")
        Accessible.description: (card.keepsInHistory ? "옆으로 밀어 보관하거나 닫기 버튼 또는 Delete 키로 지울 수 있습니다."
            : card.floating ? "옆으로 밀거나 닫기 버튼 또는 Delete 키로 닫을 수 있습니다." : "옆으로 밀거나 닫기 버튼 또는 Delete 키로 지울 수 있습니다.")
            + (card.popupReadingDescription ? " " + card.popupReadingDescription : "")
        Accessible.onPressAction: card.activate()
        // The focused surface uses the same guarded action and departure as
        // its pointer alternatives. Modified shortcuts and auto-repeat do not
        // repeatedly invoke an application action.
        Keys.onPressed: event => {
            if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier
                    || ![Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space, Qt.Key_Delete].includes(event.key)) {
                event.accepted = false;
                return;
            }
            event.accepted = true;
            if (event.isAutoRepeat) return;
            if (event.key === Qt.Key_Delete) card.requestClose();
            else card.activate();
        }

        Loader {
            anchors.fill: parent
            active: card.floating
            z: -1
            sourceComponent: SurfaceShadow { theme: card.theme; dark: card.theme.isDark === true; cornerRadius: visual.radius }
        }
        Rectangle {
            visible: visual.activeFocus
            anchors.fill: parent
            radius: parent.radius
            color: "transparent"
            border.width: 2
            border.color: card.theme.berry
        }
        // A critical notification carries the accent on its edge instead of a louder surface.
        Rectangle {
            objectName: "criticalNotificationStripe"
            visible: card.critical
            x: 0
            anchors.verticalCenter: parent.verticalCenter
            width: 4
            height: Math.max(12, parent.height - 2 * Math.min(visual.radius, parent.height / 2 - 6))
            radius: 2
            color: card.theme.berry
        }
        MouseArea {
            anchors.fill: parent
            property point pressPosition: Qt.point(0, 0)
            property bool moved: false
            property var pressedTarget: null
            onPressed: mouse => {
                pressPosition = Qt.point(mouse.x, mouse.y);
                moved = false;
                pressedTarget = card.deliveryTarget(card.defaultAction());
            }
            onPositionChanged: mouse => {
                if (pressed && Math.hypot(mouse.x - pressPosition.x, mouse.y - pressPosition.y) > 12)
                    moved = true;
            }
            onCanceled: { moved = true; pressedTarget = null; }
            onClicked: {
                const target = pressedTarget;
                pressedTarget = null;
                if (!moved) card.activate(target);
            }
        }
        ColumnLayout {
            id: content
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 14
            anchors.leftMargin: 16
            anchors.rightMargin: 8
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Rectangle {
                    Layout.alignment: Qt.AlignTop
                    Layout.preferredWidth: 40
                    Layout.preferredHeight: 40
                    radius: 12
                    color: card.theme.tint
                    clip: true
                    Image {
                        id: picture
                        transform: Translate { x: card.iconLag }
                        anchors.fill: parent
                        anchors.margins: card.note.image && !card.contentHidden ? 0 : 6
                        visible: status === Image.Ready
                        source: card.icon
                        sourceSize: Qt.size(64, 64)
                        fillMode: Image.PreserveAspectCrop
                    }
                    ShellGlyph {
                        anchors.centerIn: parent
                        width: 20
                        height: 20
                        visible: !picture.visible
                        transform: Translate { x: card.iconLag }
                        theme: card.theme
                        tone: card.theme.berry
                        source: Fluent.urlFor("notifications")
                    }
                    // A held or persistent popup is not counting down.
                    // The icon's existing seal slot keeps text and input fixed.
                    Rectangle {
                        id: readingSeal
                        objectName: "notificationReadingSeal"
                        readonly property bool held: card.popupReadingState === "held"
                        readonly property bool manual: card.popupReadingState === "manual"
                        visible: held || manual
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        anchors.margins: 1
                        width: 16; height: 16; radius: 8
                        color: card.theme.paper
                        border.width: card.theme.highContrast === true ? 2 : 1
                        border.color: card.theme.berry
                        antialiasing: true
                        Accessible.ignored: true
                        Row {
                            anchors.centerIn: parent
                            visible: readingSeal.held
                            spacing: 2
                            Rectangle { width: 2.5; height: 7; radius: 1; color: card.theme.berry }
                            Rectangle { width: 2.5; height: 7; radius: 1; color: card.theme.berry }
                        }
                        // An open-ended loop (no automatic expiry), not a lock.
                        Item {
                            anchors.centerIn: parent
                            width: 11; height: 6
                            visible: readingSeal.manual
                            Rectangle { x: 0; width: 6; height: 6; radius: 3; color: "transparent"; border.width: 1.5; border.color: card.theme.berry }
                            Rectangle { x: 5; width: 6; height: 6; radius: 3; color: "transparent"; border.width: 1.5; border.color: card.theme.berry }
                        }
                    }
                    // A fixed-slot sugar seal: filled for a new delivery,
                    // outlined and checked only after observed acknowledgement.
                    Rectangle {
                        id: readSeal
                        objectName: "notificationReadSeal"
                        readonly property bool acknowledged: card.historyReadState === "read"
                        visible: card.historyReadState !== "unknown"
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        anchors.margins: 1
                        width: 16
                        height: 16
                        radius: 8
                        color: acknowledged ? card.theme.paper : card.theme.berry
                        border.width: 1
                        border.color: acknowledged ? card.theme.berry : card.theme.paper
                        antialiasing: true
                        Accessible.ignored: true
                        Rectangle {
                            anchors.centerIn: parent
                            width: 5
                            height: width
                            radius: width / 2
                            color: card.theme.paper
                            visible: !readSeal.acknowledged
                        }
                        Text {
                            anchors.centerIn: parent
                            text: "✓"
                            font.family: card.theme.fontFamily
                            font.pixelSize: 11
                            font.weight: Font.Bold
                            color: card.theme.berry
                            visible: readSeal.acknowledged
                        }
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3
                    Text {
                        Layout.fillWidth: true
                        visible: text !== ""
                        objectName: "notificationHeaderMeta"
                        text: [card.critical ? "중요" : "", card.note.appName || "", card.when].filter(Boolean).join(" · ")
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font.family: card.theme.fontFamily
                        font.variableAxes: card.theme.fontAxes(Font.Normal)
                        font.pixelSize: card.theme.typeScale.caption
                        color: card.theme.secondary
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: text !== ""
                        objectName: "notificationSummary"
                        text: card.summaryText
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        font.family: card.theme.fontFamily
                        font.variableAxes: card.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: card.theme.typeScale.control
                        color: card.theme.ink
                    }
                    Item {
                        id: bodySlot
                        Layout.fillWidth: true
                        implicitHeight: bodyText.implicitHeight
                        visible: bodyText.text !== ""
                        // Layout reaches the final size immediately. Only the
                        // non-interactive text is clipped during expansion.
                        Item {
                            width: parent.width
                            height: Math.min(parent.height, card.bodyExpanded
                                ? card.collapsedBodyHeight + Math.max(0, parent.height - card.collapsedBodyHeight) * card.bodyReveal
                                : parent.height)
                            clip: true
                            Text {
                                id: bodyText
                                objectName: "notificationBody"
                                width: parent.width
                                text: card.bodyTextValue
                                textFormat: Text.PlainText
                                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                                maximumLineCount: card.bodyExpanded ? 24 : card.floating ? 3 : 6
                                elide: Text.ElideRight
                                font.family: card.theme.fontFamily
                                font.variableAxes: card.theme.fontAxes(Font.Normal)
                                font.pixelSize: card.theme.typeScale.caption + 1
                                color: card.theme.ink
                                transform: [
                                    Scale {
                                        origin.x: bodyText.width / 2
                                        origin.y: 0
                                        xScale: card.moving ? bodyPose.poseScale : 1
                                        yScale: xScale
                                    },
                                    Translate { y: card.moving ? bodyPose.poseY : 0 }
                                ]
                            }
                        }
                    }
                }
                TouchButton {
                    objectName: "notificationClose"
                    theme: card.theme
                    Layout.alignment: Qt.AlignTop
                    Layout.preferredWidth: 48
                    Layout.preferredHeight: 48
                    Layout.topMargin: -6
                    curve: 24
                    plain: true
                    iconSize: 16
                    symbol: "window-close"
                    label: card.floating ? "팝업 닫기" : "알림 지우기"
                    property var pressedTarget: undefined
                    onPressed: pressedTarget = card.deliveryTarget()
                    onCanceled: pressedTarget = undefined
                    onClicked: {
                        const target = pressedTarget === undefined ? card.deliveryTarget() : pressedTarget;
                        pressedTarget = undefined;
                        card.requestClose(target);
                    }
                }
            }
            TouchButton {
                id: expandBody
                objectName: "notificationExpandBody"
                theme: card.theme
                Layout.fillWidth: true
                visible: card.canExpandBody
                enabled: card.readingAvailable && !card.dismissing && !card.activationBlocked && !swipe.active
                plain: true
                text: card.bodyExpanded ? "본문 접기" : "본문 더 보기"
                Accessible.checkable: true
                Accessible.checked: card.bodyExpanded
                property var pressedIntent: undefined
                onPressed: pressedIntent = card.bodyIntent()
                onCanceled: pressedIntent = undefined
                onClicked: {
                    const expected = pressedIntent === undefined ? card.bodyIntent() : pressedIntent;
                    pressedIntent = undefined;
                    card.toggleBody(expected);
                }
            }
            GridLayout {
                // Reserve both read states so an acknowledgement cannot
                // change the row count under a second pointer.
                Layout.fillWidth: true
                visible: card.copyableText !== "" || card.historyReadTarget !== null || card.historyUnreadTarget !== null
                columns: width >= copyButton.implicitWidth + Math.max(markOneRead.implicitWidth,
                    markOneUnread.implicitWidth) + columnSpacing ? 2 : 1
                rowSpacing: 4
                columnSpacing: 8
                TouchButton {
                    id: copyButton
                    objectName: "notificationCopyText"
                    theme: card.theme
                    Layout.fillWidth: true
                    visible: card.copyableText !== ""
                    enabled: !card.dismissing && !card.activationBlocked && !swipe.active
                    plain: true
                    baseHeight: 48
                    symbol: "edit-copy"
                    accent: card.copied
                    text: card.copied ? "복사했습니다" : "내용 복사"
                    label: card.copied ? "알림 내용을 복사했습니다" : "알림 제목과 전체 본문 복사"
                    property var pressedTarget: undefined
                    onPressed: pressedTarget = card.deliveryTarget()
                    onCanceled: pressedTarget = undefined
                    onClicked: {
                        const target = pressedTarget === undefined ? card.deliveryTarget() : pressedTarget;
                        pressedTarget = undefined;
                        card.copyContents(target);
                    }
                }
                TouchButton {
                    id: markOneRead
                    objectName: "notificationMarkOneRead"
                    theme: card.theme
                    Layout.fillWidth: true
                    visible: card.historyReadTarget !== null
                    enabled: !card.dismissing && !card.activationBlocked && !swipe.active
                    plain: true
                    baseHeight: 48
                    text: "읽음 처리"
                    label: "이 알림 읽음 처리"
                    property var pressedTarget: null
                    onPressed: pressedTarget = card.historyReadTarget
                    onCanceled: pressedTarget = null
                    onClicked: {
                        const target = pressedTarget === null ? card.historyReadTarget : pressedTarget;
                        pressedTarget = null;
                        card.markHistoryRead(target);
                    }
                }
                TouchButton {
                    id: markOneUnread
                    objectName: "notificationMarkOneUnread"
                    theme: card.theme
                    Layout.fillWidth: true
                    visible: card.historyUnreadTarget !== null
                    enabled: !card.dismissing && !card.activationBlocked && !swipe.active
                    plain: true
                    baseHeight: 48
                    text: "읽지 않음으로 표시"
                    label: "이 알림을 읽지 않음으로 표시"
                    property var pressedTarget: null
                    onPressed: pressedTarget = card.historyUnreadTarget
                    onCanceled: pressedTarget = null
                    onClicked: {
                        const target = pressedTarget === null ? card.historyUnreadTarget : pressedTarget;
                        pressedTarget = null;
                        card.markHistoryUnread(target);
                    }
                }
            }
            Flow {
                id: actionFlow
                objectName: "notificationActions"
                Layout.fillWidth: true
                Layout.rightMargin: 8
                visible: actions.count > 0
                spacing: 8
                Repeater {
                    id: actions
                    // Positions, not objects: a JS array model can hand delegates a
                    // copy, while press-time consent compares the delivered action.
                    model: Policy.presentedActionIndexes(card.note, card.contentHidden)
                    TouchButton {
                        required property int modelData
                        readonly property var noteAction: card.note.actions[modelData] || null
                        objectName: "notificationAction"
                        theme: card.theme
                        width: Math.max(48, (actionFlow.width - (actions.count > 1 ? actionFlow.spacing : 0)) / Math.min(2, actions.count))
                        filled: card.floating
                        baseHeight: 48
                        text: noteAction ? noteAction.text : ""
                        property var pressedTarget: undefined
                        onPressed: pressedTarget = card.deliveryTarget(noteAction)
                        onCanceled: pressedTarget = undefined
                        onClicked: {
                            const target = pressedTarget === undefined ? card.deliveryTarget(noteAction) : pressedTarget;
                            pressedTarget = undefined;
                            card.invokeAction(noteAction, target);
                        }
                    }
                }
            }
        }
    }
    // With spatial motion disabled the back face is never exposed. Paint a
    // temporary static feedback card over the stationary notification instead.
    // It exists only during a claimed gesture and has no input or spoken role.
    Rectangle {
        objectName: "notificationStaticSwipeFeedback"
        anchors.fill: parent
        radius: visual.radius
        visible: swipe.active && !card.moving && !card.dismissing
        enabled: false
        Accessible.ignored: true
        color: card.theme.paper
        border.width: card.swipeReady || card.theme.highContrast === true ? 3 : 2
        border.color: card.swipeReady ? card.theme.berry : card.theme.secondary
        RowLayout {
            anchors.centerIn: parent
            width: Math.max(0, parent.width - 32)
            spacing: 8
            Item { Layout.fillWidth: true }
            ShellGlyph {
                theme: card.theme
                tone: card.theme.berry
                source: Fluent.urlFor(card.swipeReady ? "check" : card.keepsInHistory ? "notifications" : "window-close")
                Layout.preferredWidth: 22
                Layout.preferredHeight: 22
            }
            Text {
                objectName: "notificationStaticSwipeLabel"
                text: card.swipeFeedback
                textFormat: Text.PlainText
                font.family: card.theme.fontFamily
                font.variableAxes: card.theme.fontAxes(Font.DemiBold)
                font.weight: Font.DemiBold
                font.pixelSize: card.theme.typeScale.control
                color: card.theme.ink
                elide: Text.ElideRight
                Layout.maximumWidth: Math.max(0, parent.width - 30)
            }
            Item { Layout.fillWidth: true }
        }
    }
    // Only a real pointer pauses the reading time: touch can leave a synthesized
    // hover behind after the finger lifts.
    HoverHandler { id: hover; objectName: "notificationHover"; acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad }
    // A vertical scroll or canceled drag must never turn into a notification action.
    PointHandler {
        id: contact
        target: null
        acceptedButtons: Qt.LeftButton
        onActiveChanged: {
            if (active) card.activationBlocked = false;
            else activationReset.restart();
        }
        onPointChanged: {
            if (active && Math.hypot(point.scenePosition.x - point.scenePressPosition.x,
                                     point.scenePosition.y - point.scenePressPosition.y) > 12)
                card.activationBlocked = true;
        }
    }
    property var swipeTarget: null
    SwipeGesture {
        id: swipe
        visualSmoothing: notificationMotion.resolved.gestureVelocitySmoothing
        distanceSensitivity: notificationMotion.resolved.gestureDistanceSensitivity
        flickSensitivity: notificationMotion.resolved.gestureFlickSensitivity
        deviceFactors: notificationMotion.resolved.gestureDeviceFactors
        holdDuration: notificationMotion.resolved.gestureHoldDuration
        objectName: "notificationSwipe"
        anchors.fill: parent
        z: 1
        enabled: !card.dismissing && card.theme.touchGesturesEnabled !== false
        axis: Qt.Horizontal
        commitDistance: Math.min(120, card.width * 0.34)
        minimumFlickDistance: 48
        flickVelocity: 800
        onPressedChanged: {
            if (pressed) {
                card.swipeTarget = card.deliveryTarget();
                rebound.stop();
                card.gestureStartOffset = card.restingOffset;
                card.activationBlocked = false;
            } else if (!active && !card.dismissing) {
                releaseFallback.restart();
            }
        }
        onActiveChanged: {
            if (active) card.activationBlocked = true;
            else card.restingOffset = card.liveOffset;
        }
        onCanceled: {
            card.swipeTarget = null;
            card.returnToRest(swipe.visualVelocity * card.dragResponse.gain);
        }
        onCommitted: direction => {
            const target = card.swipeTarget;
            card.swipeTarget = null;
            // A committed user dismissal retains the existing animation
            // policy. An uncommitted old gesture cannot dismiss a new delivery.
            if (card.readingAvailable && card.sameActionTarget(target, card.deliveryTarget()))
                card.dismissWithSwipe(direction);
            else card.returnToRest(swipe.visualVelocity * card.dragResponse.gain);
        }
    }
    Timer {
        id: activationReset
        interval: 0
        onTriggered: if (!contact.active && !swipe.pressed) card.activationBlocked = false
    }
    Timer {
        id: releaseFallback
        interval: 0
        onTriggered: if (!swipe.pressed && !swipe.active) card.returnToRest()
    }
    KineticDriver {
        id: rebound
        onSampled: values => card.restingOffset = values[0]
    }
    MotionTransition {
        id: bodyPose
        style: notificationMotion
        animateOnCompleted: false
        entryX: 0
        entryY: -Math.min(8, notificationMotion.travel) * card.bodyMotionAmount
        entryScale: 1 - Math.max(0.03, 1 - notificationMotion.entryScale) * card.bodyMotionAmount
    }
    NumberAnimation {
        id: restack
        target: card
        property: "stackOffsetY"
        to: 0
        duration: notificationMotion.duration("settle")
        easing.type: notificationMotion.easing("settle")
        easing.bezierCurve: notificationMotion.bezierCurve("settle")
        easing.overshoot: notificationMotion.overshoot
    }
    // Return from the current painted pose rather than replaying an entrance.
    // The horizontal axis uses the existing kinetic rebound and its velocity;
    // the Effects track stays monotonic and reduced motion uses no geometry.
    ParallelAnimation {
        id: expiryRecovery
        NumberAnimation {
            target: card
            property: "dismissalY"
            to: 0
            duration: notificationMotion.spatial ? notificationMotion.duration("settle") : 0
            easing.type: notificationMotion.easing("settle")
            easing.bezierCurve: notificationMotion.bezierCurve("settle")
            easing.overshoot: notificationMotion.overshoot
        }
        NumberAnimation {
            target: card
            property: "dismissalScale"
            to: 1
            duration: notificationMotion.spatial ? notificationMotion.duration("settle") : 0
            easing.type: notificationMotion.easing("settle")
            easing.bezierCurve: notificationMotion.bezierCurve("settle")
            easing.overshoot: notificationMotion.overshoot
        }
        NumberAnimation {
            target: card
            property: "dismissalOpacity"
            to: 1
            duration: notificationMotion.fade ? notificationMotion.duration("fade") : 0
            easing.bezierCurve: notificationMotion.fadeCurve(true)
        }
    }
    SequentialAnimation {
        id: departure
        ParallelAnimation {
            NumberAnimation {
                id: departureX
                target: card
                property: "departurePhase"
                from: 0
                to: 1
                duration: card.departurePlan ? card.departurePlan.duration : 0
                easing.type: Easing.Linear
            }
            NumberAnimation {
                id: departureY
                target: card
                property: "dismissalY"
                duration: card.moving ? notificationMotion.duration("exit") : 0
                easing.type: notificationMotion.easing("exit")
                easing.bezierCurve: notificationMotion.bezierCurve("exit")
            }
            NumberAnimation {
                target: card
                property: "dismissalScale"
                to: notificationMotion.exitScale
                duration: card.moving ? notificationMotion.duration("exit") : 0
                easing.type: notificationMotion.easing("exit")
                easing.bezierCurve: notificationMotion.bezierCurve("exit")
            }
            NumberAnimation {
                target: card
                property: "dismissalOpacity"
                to: notificationMotion.exitOpacity
                duration: notificationMotion.fade ? notificationMotion.duration("fade") : 0
            }
        }
        ScriptAction { script: card.finishDismissal() }
    }
    NumberAnimation {
        id: arrivalMove
        target: card
        property: "entranceProgress"
        to: 1
        duration: notificationMotion.duration("enter")
        easing.type: notificationMotion.easing("enter")
        easing.bezierCurve: notificationMotion.bezierCurve("enter")
        easing.overshoot: notificationMotion.overshoot
    }
    NumberAnimation {
        id: arrivalFade
        target: card
        property: "entranceOpacity"
        to: 1
        duration: notificationMotion.duration("fade")
    }
    // Give a fresh reading window after a touch, keyboard focus, or pointer hover.
    Timer {
        id: expiry
        objectName: "notificationExpiry"
        interval: Policy.popupDuration(card.note.expireTimeout)
        running: card.popupReadingState === "reading"
        onTriggered: card.requestAutomaticExpiry()
    }
}
