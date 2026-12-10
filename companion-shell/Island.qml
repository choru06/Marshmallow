pragma ComponentBehavior: Bound
import QtQuick
import "ThemeCatalog.js" as Catalog
import Quickshell
import "motion.js" as Motion
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent
import "Format.js" as Format
import "IslandTimerDial.js" as TimerDial
import "ArtworkGeometry.js" as ArtworkGeometry

// One compact glance, with all ongoing activities available together when opened.
// Transient feedback never destroys the expanded controls or the selected player.
FocusScope {
    id: island
    required property var theme
    required property var timer
    // A native shell window can be hidden while all of its Items stay visible.
    // The owner also supplies its requested visibility, before a backing window exists.
    property bool presentationActive: true
    readonly property bool presentationVisible: visible && presentationActive
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool keyboardFocused: expanded && presentationVisible && Window.active
    property var media: null
    // The shell supplies one shared analyzer; isolated components/previews
    // retain the original local behavior for compatibility and tests.
    property var sharedSpectrum: null
    property var spectrumCommand: Quickshell.env("MARSHMALLOW_DAEMON")
        ? [Quickshell.env("MARSHMALLOW_DAEMON"), "--audio-spectrum"]
        : ["sh", "-c", 'for daemon do if [ -x "$daemon" ]; then exec "$daemon" --audio-spectrum; fi; done; exec marshmallow-daemon --audio-spectrum',
           "island-spectrum", Quickshell.shellPath("bin/marshmallow-daemon"),
           Quickshell.shellPath("../build/standalone-rust/release/marshmallow-daemon")]
    readonly property bool spectrumActive: presentationVisible && active && !expanded && primaryKind === "media"
        && mediaPlaying && theme.animationsEnabled !== false && !theme.reducedMotion && islandMotion.ambient
    property var registeredSpectrum: null
    readonly property var spectrumSource: sharedSpectrum || localSpectrum.item
    readonly property var spectrumLevels: spectrumActive && spectrumSource ? spectrumSource.levels : []
    function syncSpectrum() {
        if (registeredSpectrum && registeredSpectrum !== sharedSpectrum)
            registeredSpectrum.watch(island, false);
        registeredSpectrum = sharedSpectrum;
        if (registeredSpectrum) registeredSpectrum.watch(island, spectrumActive);
    }
    onSharedSpectrumChanged: syncSpectrum()
    onSpectrumActiveChanged: syncSpectrum()
    Component.onDestruction: if (registeredSpectrum) registeredSpectrum.watch(island, false)
    Loader {
        id: localSpectrum
        active: island.sharedSpectrum === null
        sourceComponent: SpectrumState {
            command: island.spectrumCommand
            directRequested: island.sharedSpectrum === null && island.spectrumActive
        }
    }
    property string notice: ""
    // One optional action for the notice, such as "열기" after a capture.
    property string noticeAction: ""
    property string noticeActionName: ""
    // The owner supplies the exact action object, even for identical labels.
    property var noticeActionToken: null
    signal noticeActionTriggered()
    readonly property var noticeIntent: hasNoticeAction && active && presentationVisible
        ? ({token:noticeActionToken, text:notice, label:noticeAction, name:noticeActionName}) : null
    property int level: -1
    property bool levelMuted: false
    property real availableWidth: 480
    property real availableHeight: 640
    // A maximized window reserves only a 32px status bar; floating islands use 48px.
    property int compactHeight: 48
    property bool expanded: false
    property bool pinned: false
    // The owner turns touch gestures off together with the rest of the shell's.
    property bool gesturesEnabled: true

    readonly property bool hasTimer: theme.islandShowTimer !== false && !!timer
        && (timer.running || timer.paused === true || timer.finished)
    readonly property bool hasMedia: theme.islandShowMedia !== false && !!media
        && (media.present === true || media.playing === true || media.paused === true) && !pausedRested
    // A paused tab must not sit at the top of the screen all day. Folded,
    // untouched and alone, paused music steps aside after pausedHideMs. Play
    // resuming or another track brings it back; opening or hovering it before
    // then starts the wait over.
    property int pausedHideMs: 120000
    property bool pausedRested: false
    readonly property bool mediaPlaying: !!media && media.playing === true
    readonly property string mediaTitle: media ? String(media.title || "") : ""
    readonly property bool pausedIdle: theme.islandShowMedia !== false && !!media && !mediaPlaying
        && (media.present === true || media.paused === true)
        && !expanded && !pinned && !pointer.hovered && !hasTimer && !hasLevel && !hasNotice
    function wakePausedMedia() {
        pausedRested = false;
        restartPausedRest();
    }
    function restartPausedRest() {
        if (pausedIdle && !pausedRested && pausedHideMs > 0) pausedRest.restart();
        else pausedRest.stop();
    }
    onPausedIdleChanged: restartPausedRest()
    onPausedHideMsChanged: restartPausedRest()
    onMediaPlayingChanged: if (mediaPlaying) wakePausedMedia()
    onMediaTitleChanged: wakePausedMedia()
    onMediaChanged: wakePausedMedia()
    Timer {
        id: pausedRest
        interval: Math.max(1, island.pausedHideMs)
        onTriggered: if (island.pausedIdle) island.pausedRested = true
    }
    readonly property bool hasLevel: theme.islandShowVolume !== false && level >= 0
    readonly property bool hasNotice: theme.islandShowNotices !== false && notice !== ""
    readonly property bool hasNoticeAction: hasNotice && noticeAction !== ""
    readonly property bool compactAction: !expanded && primaryKind === "notice" && hasNoticeAction
    readonly property real compactActionWidth: compactAction ? Math.max(48, actionMetrics.width + 32) + pill.radius : 0
    readonly property bool active: theme.islandEnabled !== false && (hasTimer || hasMedia || hasLevel || hasNotice)
    readonly property int activityCount: (hasTimer ? 1 : 0) + (hasMedia ? 1 : 0)
    // Completion must stay visible even when the volume keys are pressed. Other
    // feedback gets a brief turn ahead of the ongoing timer and music.
    readonly property string primaryKind: hasTimer && timer.finished ? "finished"
        : hasLevel ? "volume" : hasNotice ? "notice" : hasTimer ? "timer" : hasMedia ? "media" : ""
    readonly property int otherActivities: Math.max(0, activityCount
        - (["timer", "finished", "media"].includes(primaryKind) ? 1 : 0))
    readonly property string liveLabel: primaryKind === "finished" ? (timer.lastWasFocus ? "집중 끝" : timer.lastWasRest === true ? "휴식 끝" : "타이머 끝")
        : primaryKind === "volume" ? (levelMuted ? "음소거" : Math.max(0, Math.min(100, level)) + "%")
        : primaryKind === "notice" ? notice
        : primaryKind === "timer" ? (timer.paused === true ? "일시 정지 · " : "") + clock(timer.remaining)
        : primaryKind === "media" ? (media.playing ? "" : "일시 정지 · ") + media.title : ""
    readonly property string liveSymbol: primaryKind === "finished" ? "check" : primaryKind === "volume" ? "speaker"
        : primaryKind === "notice" ? "bell" : primaryKind === "media" ? (media.playing ? "play" : "pause") : "timer"
    // When the last activity ends, the pill fades out showing what it showed,
    // at the same width, instead of switching to an older notice mid-fade.
    property string heldKind: ""
    property string heldLabel: ""
    property string heldSymbol: "timer"
    // Keep the last painted reading while the last activity fades away.
    // Never derive progress from elapsed animation time or a guessed duration.
    property var heldTimerDial: null
    readonly property var liveTimerDial: primaryKind === "timer" && timer
        ? TimerDial.pose(primaryKind, timer.progress, timer.paused) : null
    onLiveTimerDialChanged: if (primaryKind === "timer") heldTimerDial = liveTimerDial
    readonly property var compactTimerDial: primaryKind !== "" ? liveTimerDial
        : heldKind === "timer" ? heldTimerDial : null
    function holdShown() {
        if (primaryKind === "") return;
        heldKind = primaryKind;
        heldLabel = liveLabel;
        heldSymbol = liveSymbol;
    }
    onPrimaryKindChanged: holdShown()
    onLiveLabelChanged: holdShown()
    onLiveSymbolChanged: holdShown()
    readonly property string shownKind: primaryKind !== "" ? primaryKind : heldKind
    readonly property string compactLabel: primaryKind !== "" ? liveLabel : heldLabel
    readonly property string compactSymbol: primaryKind !== "" ? liveSymbol : heldSymbol
    readonly property real layoutScale: theme.islandSize === "compact" ? 0.9 : theme.islandSize === "large" ? 1.14 : 1
    readonly property int contentInset: theme.islandSize === "compact" ? 12 : theme.islandSize === "large" ? 20 : 16
    readonly property real widthLimit: Math.max(0, Math.min(availableWidth,
        Math.round(layoutScale * (Number.isFinite(theme.islandWidth) ? Math.max(280, Math.min(480, theme.islandWidth)) : 360))))
    readonly property int autoCollapseMs: (Number.isFinite(theme.islandAutoCollapseSeconds)
        ? Math.max(0, Math.min(30, theme.islandAutoCollapseSeconds)) : 6) * 1000
    readonly property int seekStep: Format.seekStep(theme)
    readonly property bool moving: islandMotion.spatial
    property bool motionReady: false
    property bool morphPending: false
    property real displayWidth: targetWidth
    property real displayHeight: targetHeight
    property real morphStartWidth: targetWidth
    property real morphStartHeight: targetHeight
    property real displayX: 0
    property real displayY: 0
    property real displayScale: 1
    property real displayOpacity: active ? 1 : 0
    property real contentMix: expanded ? 1 : 0
    property real displayLevel: Math.max(0, Math.min(100, levelMuted ? 0 : level))
    readonly property bool kineticMorphing: kineticMorph.running
    readonly property bool morphing: pulling || morphPending || morph.running || kineticMorphing
    // A finger on the folded pill pulls it open, and one on the opened island
    // pushes it shut. While it is down the size and the two layouts follow it;
    // letting go hands its speed to the same morph a tap would have started.
    property bool pulling: false
    property bool pullOpening: true
    property real pullBase: 0
    property real pullProgress: 0
    property real pullWidthGain: 1
    property real pullHeightGain: 1
    property var pullHandoff: null
    readonly property real pullSpan: Math.max(48, openHeight - foldedHeight)
    readonly property real pullCommit: Math.max(32, Math.min(72, pullSpan * 0.4))
    function beginPull(opening, translation) {
        if (pulling || !active || !presentationVisible || expanded === opening) return;
        morphTurn.stop();
        morphPending = false;
        morph.stop();
        kineticMorph.stop();
        contentsFade.stop();
        pullHandoff = null;
        pullOpening = opening;
        pullBase = translation;
        // Reserve the far end first, so the owner is resized once.
        if (moving) {
            morphStartWidth = opening ? openWidth : foldedWidth;
            morphStartHeight = opening ? openHeight : foldedHeight;
        }
        pulling = true;
        rest.stop();
        trackPull(translation);
    }
    function trackPull(translation) {
        if (!pulling) return;
        const travel = pullOpening ? translation - pullBase : pullBase - translation;
        const amount = Math.max(0, Math.min(1, travel / pullSpan));
        pullProgress = pullOpening ? amount : 1 - amount;
        // Reduced motion keeps the gesture and drops only its live picture.
        if (!moving) return;
        // The far end of the pull is the reserved size, as for a morph.
        morphStartWidth = pullOpening ? openWidth : foldedWidth;
        morphStartHeight = pullOpening ? openHeight : foldedHeight;
        displayWidth = foldedWidth + (openWidth - foldedWidth) * pullProgress;
        displayHeight = foldedHeight + (openHeight - foldedHeight) * pullProgress;
        pullWidthGain = pullHeightGain = travel >= 0 && travel <= pullSpan ? 1 : 0;
        if (pullOpening && travel > pullSpan) {
            const widthRatio = (openWidth - foldedWidth) / pullSpan;
            const heightRatio = (openHeight - foldedHeight) / pullSpan;
            const widthResponse = Motion.pullResponse(islandMotion, (travel - pullSpan) * widthRatio, 0, 10);
            const heightResponse = Motion.pullResponse(islandMotion, (travel - pullSpan) * heightRatio, 0, 16);
            displayWidth = Math.min(availableWidth, openWidth + widthResponse.offset);
            displayHeight = Math.min(availableHeight, openHeight + heightResponse.offset);
            pullWidthGain = widthResponse.gain;
            pullHeightGain = heightResponse.gain;
        }
        contentMix = pullProgress;
    }
    function endPull(commit, velocity) {
        if (!pulling) return;
        const opening = pullOpening;
        pulling = false;
        pullProgress = 0;
        if (moving && active && presentationVisible) {
            // The finger moves the height one to one; the width keeps pace with it.
            const speed = Number.isFinite(velocity) ? velocity : 0;
            pullHandoff = [speed * pullWidthGain * (openWidth - foldedWidth) / pullSpan, speed * pullHeightGain * (openHeight - foldedHeight) / pullSpan];
        }
        if (commit) {
            if (opening) expand();
            else collapse();
        }
        // A cancelled pull changes no target, so the way back starts here.
        scheduleMorph();
        settleContents();
        restartRest();
    }
    // A gesture that ends without reporting either result still lets go.
    function abandonPull() {
        if (pulling && !openSwipe.active && !closeSwipe.active) endPull(false, 0);
    }
    // While a morph runs the owner's native window, its input region and the
    // opened layout hold one size. They change once when the morph starts and
    // once when it ends, never on every frame in between.
    // Read as functions by width and height, so a new target takes the held
    // size in the same evaluation, with no settled size in between.
    function holding() {
        return moving && active && presentationVisible
            && (morphPending || morph.running || kineticMorphing
                || pulling || Math.abs(displayWidth - targetWidth) > 0.01 || Math.abs(displayHeight - targetHeight) > 0.01);
    }
    // The larger end of the morph, with room for the spring's bounded overshoot.
    function reserve(start, target, limit) {
        return Math.min(Math.max(0, limit), Math.max(start, target) * 1.12);
    }
    readonly property bool sizeHeld: holding()
    // Input follows where the pill is going: an opening island can be used
    // at once, and a closing one gives the app under it back at once.
    readonly property real inputWidth: !active ? 0 : sizeHeld ? targetWidth : pill.width
    readonly property real inputHeight: !active ? 0 : sizeHeld ? targetHeight : pill.height
    readonly property real inputRadius: Math.min(roundness, inputHeight / 2)
    readonly property real roundness: Catalog.roleRadius(theme,"panel",typeof theme.surfaceRoundness === "number" ? theme.surfaceRoundness : 24)
    readonly property bool blendContents: islandMotion.spatial && islandMotion.fade && islandMotion.resolved.islandContentBlend > 0
    readonly property real blendPhase: Math.max(0, Math.min(1, contentMix))
    // With spatial motion the two layouts trade places by size and position:
    // the folded row shrinks away at the top of the pill while the opened
    // controls grow out of that same edge. Opacity only hides the overlap.
    // Reduced motion keeps the plain fade, or no transition at all.
    readonly property bool choreographed: moving
    function ramp(value, from, to) {
        const t = Math.max(0, Math.min(1, (value - from) / (to - from)));
        return t * t * (3 - 2 * t);
    }
    readonly property real compactOpacity: !choreographed ? (blendContents ? 1 - blendPhase : expanded ? 0 : 1 - blendPhase)
        : islandMotion.fade ? 1 - ramp(blendPhase, 0, 0.5) : blendPhase < 0.5 ? 1 : 0
    readonly property real expandedOpacity: !choreographed ? (blendContents ? blendPhase : expanded ? blendPhase : 0)
        : islandMotion.fade ? ramp(blendPhase, 0.25, 1) : blendPhase < 0.5 ? 0 : 1
    readonly property real contentTravel: choreographed
        ? Math.min(16, islandMotion.travel) * (1 + islandMotion.resolved.islandContentBlend) : 0
    readonly property real compactShift: contentTravel * 0.5 * blendPhase
    readonly property real expandedShift: -contentTravel * (1 - blendPhase)
    readonly property real compactScale: choreographed ? 1 - 0.08 * blendPhase : 1
    readonly property real expandedScale: choreographed ? 0.92 + 0.08 * blendPhase : 1
    // The folded row keeps its place in the top strip while the pill grows down.
    readonly property real compactRest: Math.min(Math.max(0, availableHeight), Math.max(24, compactHeight))
    MotionStyle {
        id: islandMotion
        theme: island.theme
        channel: "ambient"
        onSignatureChanged: if (island.motionReady) island.finishMotion()
    }
    MotionStyle { id: controlMotion; theme: island.theme; channel: "controls" }
    readonly property color ground: theme.isDark ? theme.card : theme.ink
    readonly property color text: theme.isDark ? theme.ink : theme.paper
    readonly property color faint: Qt.rgba(text.r, text.g, text.b, 0.74)
    // Both ends are always known, so a pull can run between them before
    // the island has actually opened or closed.
    readonly property real foldedWidth: Math.min(widthLimit,
        shownKind === "volume" ? 240 * layoutScale : Math.max(104 * layoutScale, compactMetrics.width + 68 * layoutScale + (shownKind === "media" ? 40 : 0) + (otherActivities > 0 ? 32 : 0) + compactActionWidth))
    readonly property real openWidth: widthLimit
    readonly property real targetWidth: expanded ? openWidth : foldedWidth
    readonly property real expandedHeight: openHeader.implicitHeight + activities.implicitHeight + 3 * contentInset
    readonly property real foldedHeight: Math.min(Math.max(0, availableHeight), Math.max(24, compactHeight))
    readonly property real openHeight: Math.min(Math.max(0, availableHeight), expandedHeight)
    readonly property real targetHeight: expanded ? openHeight : foldedHeight
    readonly property alias body: pill

    width: Math.max(pill.width, holding() ? reserve(morphStartWidth, targetWidth, availableWidth) : targetWidth)
    height: Math.max(pill.height, holding() ? reserve(morphStartHeight, targetHeight, availableHeight)
                               : targetHeight, compactAction ? 48 : 0)
    Accessible.role: Accessible.Pane
    Accessible.name: "진행 중인 일"
    Accessible.description: "Space: 재생 또는 일시 정지. 좌우 화살표: " + seekStep
        + "초 이동. Ctrl과 좌우 화살표: 이전 또는 다음 곡. Esc: 접기."
    Keys.onEscapePressed: event => { collapse(); event.accepted = true; }
    Keys.onPressed: event => {
        restartRest();
        if (!expanded && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space)) {
            expand();
            event.accepted = true;
            return;
        }
        // Focused buttons and the seek slider keep their own key behavior.
        // Shortcuts apply only to the island itself, never another window.
        if (!expanded || !hasMedia || island.Window.activeFocusItem !== island) return;
        if (event.key === Qt.Key_Space && event.modifiers === Qt.NoModifier) {
            if (!event.isAutoRepeat && media.canToggle === true) media.toggle();
            event.accepted = true;
        } else if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
            const forward = event.key === Qt.Key_Right;
            if (event.modifiers === Qt.ControlModifier) {
                if (forward && media.canNext === true) media.next();
                else if (!forward && media.canPrevious === true) media.previous();
                event.accepted = true;
            } else if (event.modifiers === Qt.NoModifier && media.canSeek === true) {
                media.seekBy(forward ? seekStep : -seekStep, media.trackKey);
                event.accepted = true;
            }
        }
    }

    function clock(seconds) { return Format.countdown(seconds); }
    // Ticking digits keep one width each, so a countdown never shifts sideways.
    readonly property var tabularFigures: ({"tnum": 1})
    function finishMotion() {
        morphTurn.stop();
        morphPending = false;
        morph.stop();
        kineticMorph.stop();
        presentationMove.stop();
        presentationFade.stop();
        contentsFade.stop();
        levelChange.stop();
        displayWidth = targetWidth;
        displayHeight = targetHeight;
        morphStartWidth = targetWidth;
        morphStartHeight = targetHeight;
        displayX = 0;
        displayY = 0;
        displayScale = 1;
        displayOpacity = active ? 1 : 0;
        contentMix = expanded ? 1 : 0;
        if (level >= 0) displayLevel = Math.max(0, Math.min(100, levelMuted ? 0 : level));
    }
    function scheduleMorph() {
        // A pull owns the size until it ends, which then schedules the morph.
        if (!motionReady || morphPending || pulling) return;
        morphStartWidth = Math.max(displayWidth, pill.width);
        morphStartHeight = Math.max(displayHeight, pill.height);
        morphPending = true;
        morphTurn.restart();
    }
    Timer { id: morphTurn; interval: 0; onTriggered: island.updateMorph() }
    function updateMorph() {
        morphPending = false;
        const released = pullHandoff;
        pullHandoff = null;
        const inherited = released || (kineticMorph.running ? kineticMorph.currentVelocities() : [0, 0]);
        morph.stop();
        kineticMorph.stop();
        if (displayWidth === targetWidth && displayHeight === targetHeight) return;
        if (!moving || !active || !presentationVisible) {
            displayWidth = targetWidth;
            displayHeight = targetHeight;
            morphStartWidth = targetWidth;
            morphStartHeight = targetHeight;
            return;
        }
        // A released finger always passes its speed on, at full strength.
        const amount = released ? 1 : islandMotion.resolved.islandMorphMomentum;
        if (amount <= 0) {
            // Explicit legacy opt-out preserves the original morph.
            morphStartWidth = displayWidth;
            morphStartHeight = displayHeight;
            morph.restart();
            return;
        }
        // Start from the painted dimensions, not the hidden overshoot of a
        // bounded previous plan. Discard a tangent that points out of the
        // available screen space even when the previous plan hit it exactly.
        const startW = pill.width, startH = pill.height;
        const actualVx = Math.abs(displayWidth - startW) < 0.001
            ? Motion.boundedPoseVelocity(startW, inherited[0] || 0, 0, availableWidth) : 0;
        const actualVy = Math.abs(displayHeight - startH) < 0.001
            ? Motion.boundedPoseVelocity(startH, inherited[1] || 0, 0, availableHeight) : 0;
        displayWidth = startW;
        displayHeight = startH;
        morphStartWidth = startW;
        morphStartHeight = startH;
        const duration = islandMotion.duration("settle");
        const recipe = Object.assign({}, islandMotion.resolved, {gestureMomentum: 1});
        kineticMorph.start([
            Motion.kineticPlan(Motion.axisRecipe(recipe, "x"), startW, targetWidth, actualVx * amount, duration, "settle"),
            Motion.kineticPlan(Motion.axisRecipe(recipe, "y"), startH, targetHeight, actualVy * amount, duration, "settle")
        ]);
    }
    KineticDriver {
        id: kineticMorph
        onSampled: values => {
            island.displayWidth = values[0];
            island.displayHeight = values[1];
        }
    }
    function present() {
        if (!motionReady) return;
        if (!presentationVisible) { finishMotion(); return; }
        presentationMove.stop();
        presentationFade.stop();
        if (active && displayOpacity === 0) {
            displayX = islandMotion.entryX;
            displayY = islandMotion.entryY;
            displayScale = islandMotion.entryScale;
            displayOpacity = islandMotion.entryOpacity;
        }
        const role = active ? "enter" : "exit";
        for (const animation of [moveX, moveY, moveScale]) {
            animation.duration = islandMotion.duration(role);
            animation.easing.type = islandMotion.easing(role);
            animation.easing.bezierCurve = islandMotion.bezierCurve(role);
        }
        moveX.to = active ? 0 : islandMotion.exitX;
        moveY.to = active ? 0 : islandMotion.exitY;
        moveScale.to = active ? 1 : islandMotion.exitScale;
        fadeTo.to = active ? 1 : islandMotion.exitOpacity;
        fadeTo.duration = islandMotion.duration("fade");
        if (moving) presentationMove.restart();
        else { displayX = 0; displayY = 0; displayScale = 1; }
        if (islandMotion.fade) presentationFade.restart();
        else displayOpacity = active ? 1 : 0;
    }
    function updateLevel() {
        if (!motionReady) return;
        // The level that just ended stays drawn while the pill fades out.
        if (level < 0) return;
        levelChange.stop();
        levelChange.to = Math.max(0, Math.min(100, levelMuted ? 0 : level));
        if (moving && presentationVisible) levelChange.restart();
        else displayLevel = Math.max(0, Math.min(100, levelMuted ? 0 : level));
    }
    function expand() { if (active && presentationVisible) expanded = true; }
    // Clicking anywhere else takes the keyboard from the island's window. An
    // opened, unpinned island then folds at once instead of waiting for its
    // timer. Only a window that had the keyboard while open can lose it: an
    // island opened without focus (a shortcut, no compositor grant) keeps
    // the timer and Esc.
    readonly property bool windowActive: Window.active
    property bool heldKeyboard: false
    function windowActivityChanged(isActive) {
        if (isActive) { heldKeyboard = expanded; return; }
        const outside = expanded && heldKeyboard && !pinned;
        heldKeyboard = false;
        if (outside) collapse();
    }
    onWindowActiveChanged: windowActivityChanged(windowActive)
    // The folded music pill: a middle click plays or pauses without opening it.
    readonly property bool compactMediaToggle: !expanded && primaryKind === "media" && media && media.canToggle === true
    function toggleCompactMedia() {
        if (!compactMediaToggle) return false;
        media.toggle();
        return true;
    }
    function collapse() { expanded = false; pinned = false; }
    function toggleExpanded() { if (expanded) collapse(); else expand(); }
    readonly property bool mediaEditing: !!mediaSection.item && mediaSection.item.seekEditing
    function restartRest() {
        if (expanded && !pinned && autoCollapseMs > 0 && !pointer.hovered && !pulling
            && !mediaEditing && !activityScroll.moving) rest.restart();
        else rest.stop();
    }
    function revealControl(control) {
        if (!expanded || !control) return;
        let ancestor = control.parent;
        while (ancestor && ancestor !== activities) ancestor = ancestor.parent;
        if (ancestor !== activities) return;
        const top = control.mapToItem(activities, 0, 0).y;
        if (top < activityScroll.contentY) activityScroll.contentY = top;
        else if (top + control.height > activityScroll.contentY + activityScroll.height)
            activityScroll.contentY = top + control.height - activityScroll.height;
    }
    function requestControlsFocus() {
        // Only an explicit expansion can request focus. A queued request must
        // not reactivate the window after a close, fullscreen change or hide.
        Qt.callLater(() => {
            if (!expanded || !presentationVisible) return;
            forceActiveFocus(Qt.OtherFocusReason);
        });
    }
    function syncPresentation() {
        if (!motionReady) return;
        if (!presentationVisible) {
            collapse();
            pill.focus = false;
            finishMotion();
        } else if (active) {
            finishMotion();
            displayOpacity = 0;
            present();
        } else finishMotion();
    }
    Component.onCompleted: {
        if (primaryKind === "timer") heldTimerDial = liveTimerDial;
        motionReady = true; syncPresentation(); syncSpectrum();
    }
    // Showing the window is itself driven by displayOpacity, so prepare the
    // entry pose after that change settles instead of from inside it.
    onPresentationVisibleChanged: if (presentationVisible) Qt.callLater(syncPresentation)
                                  else syncPresentation()
    onTargetWidthChanged: scheduleMorph()
    onTargetHeightChanged: scheduleMorph()
    onLevelChanged: updateLevel()
    onLevelMutedChanged: updateLevel()
    onActiveChanged: { if (!active) collapse(); present(); }
    onExpandedChanged: {
        heldKeyboard = expanded && windowActive;
        if (motionReady && expanded && !presentationVisible) { collapse(); return; }
        if (!expanded) pinned = false;
        else {
            activityScroll.contentY = 0;
            // ScrollView is a focus scope. Clear the old child focus before
            // focusing the pane so opening it actually enables its shortcuts.
            compactButton.focus = false;
            activityView.focus = false;
            forceActiveFocus(Qt.PopupFocusReason);
        }
        restartRest();
        settleContents();
    }
    function settleContents() {
        if (!motionReady) return;
        contentsFade.stop();
        contentsFade.to = expanded ? 1 : 0;
        // The contents travel on the morph's clock; a plain fade keeps its own.
        contentsFade.duration = islandMotion.duration(moving ? "settle" : "fade");
        contentsFade.easing.type = moving ? Easing.OutCubic : Easing.Linear;
        if ((moving || islandMotion.fade) && presentationVisible) contentsFade.restart();
        else contentMix = expanded ? 1 : 0;
    }
    onPinnedChanged: restartRest()
    onAutoCollapseMsChanged: restartRest()
    Timer { id: rest; interval: island.autoCollapseMs; onTriggered: island.collapse() }
    // Touch can leave a synthesized hover behind after the finger lifts, which
    // would hold the island open. Only a real pointer pauses auto-collapse.
    HoverHandler {
        id: pointer
        objectName: "islandHover"
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        onHoveredChanged: island.restartRest()
    }
    TextMetrics {
        id: actionMetrics
        text: island.noticeAction
        font.family: island.theme.fontFamily
        font.pixelSize: 14
        font.weight: Font.DemiBold
    }
    function sameNoticeIntent(expected, current) {
        return !!expected && !!current && expected.token === current.token
            && expected.text === current.text && expected.label === current.label
            && expected.name === current.name;
    }
    function runNoticeAction(expected) {
        if (!sameNoticeIntent(expected, noticeIntent)) return;
        noticeActionTriggered();
    }
    // The compact and expanded affordances share one press/release contract.
    // A transient replacement or hiding invalidates the held intent forever,
    // even if the original notice becomes visible again before release.
    component NoticeButton: Button {
        readonly property var liveIntent: visible && enabled ? island.noticeIntent : null
        property var heldIntent: null
        property bool holdingNotice: false
        property bool invalidated: false
        onLiveIntentChanged: {
            if (holdingNotice && !island.sameNoticeIntent(heldIntent, liveIntent))
                invalidated = true;
        }
        function beginNoticePress() {
            heldIntent = liveIntent;
            invalidated = !heldIntent;
            holdingNotice = true;
        }
        function resetNoticePress() {
            holdingNotice = false;
            invalidated = false;
            heldIntent = null;
        }
        function finishNoticePress() {
            // Direct keyboard/accessibility clicks may not have pressed().
            const expected = holdingNotice ? heldIntent : liveIntent;
            const valid = !invalidated && island.sameNoticeIntent(expected, liveIntent);
            resetNoticePress();
            if (valid && island.sameNoticeIntent(expected, liveIntent))
                island.runNoticeAction(expected);
        }
        onPressed: { beginNoticePress(); island.restartRest(); }
        onCanceled: resetNoticePress()
        onClicked: finishNoticePress()
    }
    TextMetrics {
        id: compactMetrics
        text: island.compactLabel
        font.family: island.theme.fontFamily
        font.pixelSize: 14
        font.weight: Font.DemiBold
        font.features: island.tabularFigures
    }

    ParallelAnimation {
        id: morph
        NumberAnimation {
            target: island; property: "displayWidth"; to: island.targetWidth
            duration: islandMotion.duration("settle")
            easing.type: islandMotion.easing("settle")
            easing.bezierCurve: islandMotion.bezierCurve("settle")
        }
        NumberAnimation {
            target: island; property: "displayHeight"; to: island.targetHeight
            duration: islandMotion.duration("settle")
            easing.type: islandMotion.easing("settle")
            easing.bezierCurve: islandMotion.bezierCurve("settle")
        }
    }
    // Targets are set by present() before each start: a change handler can run
    // before bindings on these animations have followed the same change.
    ParallelAnimation {
        id: presentationMove
        NumberAnimation { id: moveX; target: island; property: "displayX"; easing.overshoot: islandMotion.overshoot }
        NumberAnimation { id: moveY; target: island; property: "displayY"; easing.overshoot: islandMotion.overshoot }
        NumberAnimation { id: moveScale; target: island; property: "displayScale"; easing.overshoot: islandMotion.overshoot }
    }
    SequentialAnimation {
        id: presentationFade
        NumberAnimation {
            id: fadeTo
            target: island; property: "displayOpacity"
        }
        ScriptAction { script: { if (!island.active) island.displayOpacity = 0; } }
    }
    NumberAnimation {
        id: contentsFade
        target: island; property: "contentMix"
    }
    NumberAnimation {
        id: levelChange
        target: island; property: "displayLevel"
        duration: islandMotion.duration("press")
        easing.type: islandMotion.easing("press")
        easing.bezierCurve: islandMotion.bezierCurve("press")
    }

    // The island uses its own dark surfaces while sharing the control motion recipe.
    component ActionSurface: Rectangle {
        id: actionSurface
        required property var control
        property bool solid: false
        property real pressure: 0
        readonly property real contentOffsetX: pull.offset.x
        readonly property real contentOffset: (controlMotion.spatial ? pressure * controlMotion.pressDepth : 0) + pull.offset.y
        PointerPull {
            id: pull
            objectName: "islandPointerPull"
            control: actionSurface.control
            theme: island.theme
            pressed: actionSurface.control.down
        }
        function settlePressure() {
            pressureChange.stop();
            pressure = island.presentationVisible && controlMotion.spatial && control.down ? 1 : 0;
        }
        function updatePressure() {
            pressureChange.stop();
            if (island.presentationVisible && controlMotion.spatial) pressureChange.restart();
            else pressure = 0;
        }
        Component.onCompleted: settlePressure()
        Connections { target: actionSurface.control; function onDownChanged() { actionSurface.updatePressure(); } }
        Connections {
            target: controlMotion
            function onSignatureChanged() { actionSurface.settlePressure(); }
            function onSpatialChanged() { actionSurface.settlePressure(); }
        }
        Connections { target: island; function onPresentationVisibleChanged() { actionSurface.settlePressure(); } }
        radius: 12
        color: solid ? island.text : island.theme.highContrast === true ? island.ground
            : Qt.rgba(1, 1, 1, control.down || control.checked ? 0.20 : control.hovered ? 0.16 : 0.10)
        border.width: control.visualFocus ? 2 : island.theme.highContrast === true ? 1 : 0
        border.color: solid ? island.ground : island.text
        transform: [
            Translate { x: actionSurface.contentOffsetX; y: actionSurface.contentOffset },
            Scale {
                origin.x: actionSurface.width / 2
                origin.y: actionSurface.height / 2
                xScale: controlMotion.spatial ? 1 + actionSurface.pressure * controlMotion.stretch * 0.3 : 1
                yScale: controlMotion.spatial ? 1 - actionSurface.pressure * controlMotion.stretch : 1
            }
        ]
        NumberAnimation {
            id: pressureChange
            target: actionSurface; property: "pressure"; to: actionSurface.control.down ? 1 : 0
            duration: controlMotion.duration(actionSurface.control.down ? "press" : "release")
            easing.type: controlMotion.easing(actionSurface.control.down ? "press" : "release")
            easing.bezierCurve: controlMotion.bezierCurve(actionSurface.control.down ? "press" : "release")
        }
    }

    component Label: Text {
        property int textWeight: Font.Normal
        color: island.text
        textFormat: Text.PlainText
        font.family: island.theme.fontFamily
        font.weight: textWeight
        font.variableAxes: island.theme.fontAxes(textWeight)
        font.pixelSize: 14
        elide: Text.ElideRight
    }
    component RoundButton: Button {
        id: round
        property string symbol: ""
        property bool solid: false
        implicitWidth: 48
        implicitHeight: 48
        padding: 0
        focusPolicy: Qt.StrongFocus
        opacity: enabled ? 1 : 0.4
        onPressed: island.restartRest()
        onActiveFocusChanged: if (activeFocus) { island.restartRest(); island.revealControl(round); }
        background: ActionSurface {
            id: roundSurface
            control: round
            solid: round.solid
        }
        contentItem: Item {
            transform: Translate { x: roundSurface.contentOffsetX; y: roundSurface.contentOffset }
            ShellGlyph {
                anchors.centerIn: parent
                width: 20
                height: 20
                theme: island.theme
                tone: round.solid ? island.ground : island.faint
                source: Fluent.urlFor(round.symbol)
                visible: round.symbol !== ""
            }
            Label {
                anchors.fill: parent
                visible: round.symbol === ""
                text: round.text
                textWeight: Font.DemiBold
                font.pixelSize: 12
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                color: round.solid ? island.ground : island.faint
            }
        }
    }
    component MediaRoundButton: RoundButton {
        id: transport
        required property string transportCommand
        property real seconds: 0
        MediaActionGuard {
            control: transport
            media: island.media
            transportCommand: transport.transportCommand
            seconds: transport.seconds
        }
    }
    component ProgressTrack: Rectangle {
        id: track
        property real progress: 0
        property bool sugarFinish: false
        readonly property bool solidTrack: island.theme.highContrast === true || island.theme.reduceTransparency === true
        readonly property real gloss: Number.isFinite(island.theme.glossStrength)
            ? Math.max(0, Math.min(100, island.theme.glossStrength)) / 100 : 0.6
        readonly property var pose: TimerDial.trackGeometry(width, height, progress)
        implicitHeight: 4
        radius: height / 2
        color: solidTrack ? "transparent" : Qt.rgba(island.text.r, island.text.g, island.text.b, 0.18)
        border.width: solidTrack ? 1 : 0
        border.color: island.text
        Accessible.ignored: true
        Rectangle {
            objectName: "islandProgressFill"
            width: track.pose.width
            height: parent.height
            radius: track.pose.radius
            visible: width > 0
            color: island.text
            Rectangle {
                objectName: "islandProgressGlaze"
                visible: track.sugarFinish && !track.solidTrack && track.gloss > 0
                    && (island.theme.effectiveGraphicsQuality || island.theme.graphicsQuality) !== "simple"
                    && track.pose.highlightVisible
                x: 3; y: 1
                width: track.pose.highlightWidth
                height: 2
                radius: 1
                color: island.ground
                opacity: track.gloss * 0.25
            }
        }
    }
    component Bars: Row {
        id: bars
        spacing: 2
        Layout.minimumHeight: 16
        Layout.maximumHeight: 16
        Repeater {
            model: 6
            Rectangle {
                id: bar
                required property int index
                objectName: "islandMediaBar-" + index
                width: 3
                anchors.bottom: parent.bottom
                radius: width / 2
                color: island.text
                height: 3 + (bars.height - 3) * (island.spectrumLevels[index] || 0)
                Behavior on height {
                    id: response
                    enabled: island.presentationVisible && islandMotion.ambient
                    NumberAnimation {
                        duration: response.targetValue > bar.height ? 40 : 100
                        easing.type: Easing.OutQuad
                    }
                }
            }
        }
    }

    MaterialSurface {
        id: pill
        theme: island.theme
        surfaceRole: "panel"
        decorative: island.expanded
        holdFinishRaster: island.morphing || island.sizeHeld
        anchors.horizontalCenter: parent.horizontalCenter
        // The displayed spring is bounded both around its target and by the
        // space reserved by ScreenShell, including a narrow/rotated screen.
        width: Math.min(island.reserve(island.morphStartWidth, island.targetWidth, island.availableWidth),
            Math.max(Math.min(island.morphStartWidth, island.targetWidth) * 0.975, island.displayWidth))
        height: Math.min(island.reserve(island.morphStartHeight, island.targetHeight, island.availableHeight),
            Math.max(Math.min(island.morphStartHeight, island.targetHeight) * 0.975, island.displayHeight))
        radius: Math.min(island.roundness, height / 2)
        color: Qt.rgba(island.ground.r, island.ground.g, island.ground.b,
            island.theme.reduceTransparency === true || island.theme.highContrast === true ? 1 : 0.84)
        border.width: 1
        border.color: island.theme.highContrast === true ? island.text : Qt.rgba(1, 1, 1, 0.10)
        clip: true
        scale: Math.min(1.035, island.displayScale)
        opacity: island.displayOpacity
        transform: Translate { x: island.displayX; y: island.displayY }
        enabled: island.active && island.presentationVisible
        Rectangle {
            anchors.top: parent.top
            anchors.topMargin: 1
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: pill.radius
            anchors.rightMargin: pill.radius
            height: 1
            color: Qt.rgba(1, 1, 1, 0.16)
            visible: island.theme.highContrast !== true && island.theme.reduceTransparency !== true
            Accessible.ignored: true
        }
        // Settle presentation geometry before a pointer starts a real action.
        PointHandler {
            target: null
            acceptedButtons: Qt.LeftButton
            onActiveChanged: if (active) island.finishMotion()
        }

        Button {
            id: compactButton
            objectName: "islandExpand"
            anchors.fill: parent
            visible: !island.expanded
            enabled: island.active
            focusPolicy: Qt.StrongFocus
            Accessible.name: island.compactLabel + " · 자세히 보기"
            Accessible.description: island.compactMediaToggle ? "가운데 버튼: 재생 또는 일시 정지"
                : island.liveTimerDial !== null ? "경과 " + Math.round(island.liveTimerDial.fraction * 100) + "%" : ""
            onClicked: island.expand()
            // The pill and its input area stay put; only the folded row follows.
            PointerPull { id: compactPull; objectName: "islandCompactPull"; control: compactButton; theme: island.theme; pressed: compactButton.down }
            TapHandler {
                objectName: "islandMiddleClick"
                acceptedButtons: Qt.MiddleButton
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                onTapped: island.toggleCompactMedia()
            }
            background: Rectangle {
                color: compactButton.down ? Qt.rgba(island.text.r, island.text.g, island.text.b, 0.10) : "transparent"
                radius: pill.radius
                border.width: compactButton.visualFocus ? 2 : 0
                border.color: island.text
            }
            contentItem: Item { }
        }
        RowLayout {
            id: closed
            y: (Math.min(parent.height, island.compactRest) - height) / 2
            x: 14
            width: Math.max(0, parent.width - 28 - island.compactActionWidth)
            spacing: 8
            opacity: island.compactOpacity
            visible: opacity > 0
            transform: [
                Scale {
                    origin.x: closed.width / 2
                    origin.y: closed.height / 2
                    xScale: island.compactScale
                    yScale: island.compactScale
                },
                Translate { x: compactPull.offset.x; y: island.compactShift + compactPull.offset.y }
            ]
            enabled: false
            Accessible.ignored: true
            // Keep one fixed slot across loading, failure, policy and ready
            // states. Album art may replace the glyph but cannot reflow text.
            Item {
                id: compactIconSlot
                objectName: "islandCompactIconSlot"
                visible: island.compactTimerDial === null
                Layout.preferredWidth: ArtworkGeometry.compactSlot(island.shownKind, island.compactRest)
                Layout.preferredHeight: Layout.preferredWidth
                Item {
                    anchors.fill: parent
                    visible: island.shownKind === "media" && compactArtwork.showingArtwork
                    clip: true
                    MediaArtwork {
                        id: compactArtwork
                        objectName: "islandCompactArtwork"
                        // MediaArtwork insets its image by six pixels.
                        anchors.fill: parent
                        anchors.margins: -6
                        theme: island.theme
                        foreground: island.text
                        artworkUrl: island.media ? (island.media.artworkUrl || "") : ""
                        title: island.mediaTitle
                        preloadForReady: true
                        active: island.presentationVisible && !island.expanded && island.primaryKind === "media"
                            && compactIconSlot.width > 0
                    }
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: -4
                        color: "transparent"
                        border.color: island.ground
                        border.width: 4
                        radius: 10
                    }
                }
                ShellGlyph {
                    objectName: "islandCompactGlyph"
                    visible: island.compactTimerDial === null
                        && !(island.shownKind === "media" && compactArtwork.showingArtwork)
                    anchors.centerIn: parent
                    width: Math.min(18, parent.width, parent.height)
                    height: width
                    theme: island.theme
                    tone: island.text
                    source: Fluent.urlFor(island.compactSymbol)
                }
            }
            // Reuse the exact 18px glyph slot: the reading never changes the
            // pill's measured width, native input bounds or morph geometry.
            Loader {
                objectName: "islandCompactTimerDial"
                visible: island.compactTimerDial !== null
                active: island.compactTimerDial !== null && island.presentationVisible
                    && island.compactOpacity > 0
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
                Accessible.ignored: true
                sourceComponent: TimerProgressDial {
                    pose: island.compactTimerDial || ({fraction: 0, sweep: 0, paused: false})
                    foreground: island.text
                    highContrast: island.theme.highContrast === true
                }
            }
            ProgressTrack {
                visible: island.shownKind === "volume"
                Layout.fillWidth: true
                Layout.preferredHeight: 5
                progress: island.displayLevel / 100
            }
            Label {
                objectName: "islandCompactLabel"
                Layout.fillWidth: island.shownKind !== "volume"
                text: island.compactLabel
                textWeight: Font.DemiBold
                font.features: island.tabularFigures
            }
            Bars { visible: island.shownKind === "media"; Layout.preferredHeight: 16 }
            Label {
                visible: island.otherActivities > 0
                text: "+" + island.otherActivities
                font.pixelSize: 12
                color: island.faint
            }
        }

        Item {
            id: open
            anchors.top: parent.top
            anchors.topMargin: island.contentInset
            anchors.horizontalCenter: parent.horizontalCenter
            // Laid out at the opened size even while folded, so the target
            // height is known before opening and a morph never reflows it:
            // the pill's clip reveals and covers it instead.
            width: Math.max(0, island.widthLimit - 2 * island.contentInset)
            height: Math.max(0, (island.sizeHeld ? Math.max(island.morphStartHeight, island.targetHeight) : pill.height) - 2 * island.contentInset)
            opacity: island.expandedOpacity
            transform: [
                Scale {
                    origin.x: open.width / 2
                    origin.y: 0
                    xScale: island.expandedScale
                    yScale: island.expandedScale
                },
                Translate { y: island.expandedShift }
            ]
            enabled: island.expanded
            Accessible.ignored: !island.expanded
            RowLayout {
                id: openHeader
                width: parent.width
                spacing: 8
                Label {
                    Layout.fillWidth: true
                    text: island.pinned ? "고정됨" : "진행 중인 일"
                    color: island.faint
                    font.pixelSize: 13
                }
                RoundButton {
                    objectName: "islandPin"
                    symbol: "pin"
                    checkable: true
                    checked: island.pinned
                    Accessible.name: island.pinned ? "펼침 고정 해제" : "펼친 상태로 고정"
                    onClicked: island.pinned = !island.pinned
                }
                RoundButton {
                    objectName: "islandCollapse"
                    symbol: "dismiss"
                    Accessible.name: "진행 중인 일 접기"
                    onClicked: island.collapse()
                }
            }
            ScrollView {
                id: activityView
                y: openHeader.height + island.contentInset
                width: parent.width
                height: Math.max(0, parent.height - y)
                padding: 0
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ScrollBar.vertical.policy: ScrollBar.AsNeeded
                Flickable {
                    id: activityScroll
                    objectName: "islandScroll"
                    contentWidth: width
                    contentHeight: activities.implicitHeight
                    flickableDirection: Flickable.VerticalFlick
                    boundsBehavior: Flickable.StopAtBounds
                    // Held controls keep the activities still (see PointerPull).
                    readonly property int interactionLocks: activityHold.count
                    // The island deliberately holds immediately: a resting control
                    // must prevent the parent pill's fold gesture from taking over.
                    function acquireScrollLock(immediate) { return activityHold.acquire(true); }
                    function releaseScrollLock(token) { activityHold.release(token); }
                    ScrollContactLock {
                        id: activityHold
                        presentationActive: island.expanded && island.presentationVisible
                            && activityScroll.visible && activityScroll.enabled && !!activityScroll.Window.window
                            && activityScroll.Window.visibility !== Window.Hidden && activityScroll.Window.visibility !== Window.Minimized
                        dragging: activityScroll.dragging
                        onLockStarted: activityScroll.cancelFlick()
                    }
                    readonly property bool scrollable: contentHeight > height
                    interactive: island.expanded && scrollable && interactionLocks === 0
                    clip: true
                    onMovementStarted: island.restartRest()
                    onMovementEnded: island.restartRest()
                    function clampPosition() {
                        contentY = Math.max(0, Math.min(contentY, Math.max(0, contentHeight - height)));
                    }
                    onContentHeightChanged: clampPosition()
                    onHeightChanged: clampPosition()
                    ColumnLayout {
                        id: activities
                        // Reserve a little space for the scroll indicator.
                        width: Math.max(0, activityScroll.width - 8)
                        spacing: 12
                        ColumnLayout {
                            visible: island.hasNotice
                            Layout.fillWidth: true
                            spacing: 8
                            Label {
                                Layout.fillWidth: true
                                text: island.notice
                                wrapMode: Text.Wrap
                                maximumLineCount: 4
                                Accessible.role: Accessible.StaticText
                            }
                            NoticeButton {
                                id: noticeActionButton
                                objectName: "islandNoticeAction"
                                visible: island.hasNoticeAction
                                Layout.alignment: Qt.AlignRight
                                implicitHeight: 48
                                implicitWidth: Math.max(76, actionMetrics.width + 40)
                                focusPolicy: Qt.StrongFocus
                                Accessible.name: island.noticeActionName || island.noticeAction
                                onActiveFocusChanged: if (activeFocus) { island.restartRest(); island.revealControl(noticeActionButton); }
                                background: ActionSurface { id: noticeActionSurface; control: noticeActionButton; solid: true }
                                contentItem: Label {
                                    transform: Translate { x: noticeActionSurface.contentOffsetX; y: noticeActionSurface.contentOffset }
                                    text: island.noticeAction
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    textWeight: Font.DemiBold
                                    color: island.ground
                                }
                            }
                        }
                        RowLayout {
                            visible: island.hasLevel
                            Layout.fillWidth: true
                            spacing: 8
                            ShellGlyph {
                                theme: island.theme
                                tone: island.text
                                source: Fluent.urlFor("speaker")
                                Layout.preferredWidth: 20
                                Layout.preferredHeight: 20
                            }
                            ProgressTrack {
                                Layout.fillWidth: true
                                progress: island.displayLevel / 100
                            }
                            Label {
                                text: island.levelMuted ? "음소거" : Math.max(0, Math.min(100, island.level)) + "%"
                                font.features: island.tabularFigures
                            }
                        }
                        Loader {
                            id: timerSection
                            objectName: "islandTimerSection"
                            Layout.fillWidth: true
                            visible: island.hasTimer
                            active: false
                            // Construct before an opening gesture needs the measured height.
                            // Retain controls across transient feedback and activity changes.
                            Component.onCompleted: if (island.hasTimer) active = true
                            Connections {
                                target: island
                                function onHasTimerChanged() {
                                    if (island.hasTimer) timerSection.active = true;
                                }
                            }
                            sourceComponent: ColumnLayout {
                                spacing: 8
                                RowLayout {
                                    Layout.fillWidth: true
                                    Label {
                                        Layout.fillWidth: true
                                        text: !island.timer ? "타이머"
                                            : island.timer.focus || (island.timer.finished && island.timer.lastWasFocus) ? "집중"
                                            : island.timer.rest === true || (island.timer.finished && island.timer.lastWasRest === true) ? "휴식" : "타이머"
                                        color: island.faint
                                        font.pixelSize: 13
                                    }
                                    Label {
                                        text: island.timer && island.timer.paused ? "일시 정지" : island.timer && island.timer.finished ? "완료" : ""
                                        visible: text !== ""
                                        color: island.faint
                                        font.pixelSize: 13
                                    }
                                }
                                Label {
                                    objectName: "islandTimerClock"
                                    Layout.fillWidth: true
                                    text: island.timer && island.timer.finished
                                        ? (island.timer.canRepeat === true ? island.clock(island.timer.total) + " 완료" : "시간이 다 됐습니다")
                                        : island.clock(island.timer ? island.timer.remaining : 0)
                                    textWeight: Font.Bold
                                    font.features: island.tabularFigures
                                    font.pixelSize: island.timer && island.timer.finished ? 23 : 32
                                }
                                ProgressTrack {
                                    objectName: "islandTimerProgress"
                                    sugarFinish: true
                                    implicitHeight: 8
                                    Layout.fillWidth: true
                                    visible: !!island.timer && (island.timer.finished === true || Number.isFinite(island.timer.progress))
                                    // Completion is an explicit state, not a stale sampled percentage.
                                    progress: !island.timer ? 0 : island.timer.finished ? 1
                                        : Number.isFinite(island.timer.progress) ? island.timer.progress : 0
                                }
                                GridLayout {
                                    Layout.fillWidth: true
                                    columns: width >= 248 ? 4 : 2
                                    columnSpacing: 8
                                    rowSpacing: 8
                                    RoundButton {
                                        id: resetPaused
                                        objectName: "islandTimerResetPaused"
                                        visible: !!island.timer && island.timer.paused === true && island.timer.finished !== true
                                            && typeof island.timer.resetPaused === "function"
                                        enabled: visible && island.timer.canResetPaused === true
                                        Layout.fillWidth: true
                                        Layout.columnSpan: 2
                                        Layout.minimumWidth: 48
                                        text: qsTr("시간 초기화")
                                        Accessible.name: qsTr("일시 정지한 타이머를 전체 설정 시간으로 초기화")
                                        onClicked: {
                                            if (activeFocus) islandPause.forceActiveFocus(Qt.TabFocusReason);
                                            island.timer.resetPaused();
                                        }
                                        Keys.onReturnPressed: event => {
                                            if (!event.isAutoRepeat && enabled) resetPaused.click();
                                            event.accepted = true;
                                        }
                                        Keys.onEnterPressed: event => {
                                            if (!event.isAutoRepeat && enabled) resetPaused.click();
                                            event.accepted = true;
                                        }
                                    }
                                    RoundButton {
                                        id: less
                                        objectName: "islandSubtractMinute"
                                        visible: !!island.timer && !island.timer.finished
                                            && typeof island.timer.subtractMinute === "function"
                                        enabled: visible && island.timer.canSubtractMinute === true
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 48
                                        text: "−1분"
                                        Accessible.name: "타이머 1분 빼기"
                                        Accessible.description: enabled ? "" : "남은 시간이 1분 이하면 줄일 수 없습니다."
                                        onClicked: island.timer.subtractMinute()
                                        Keys.onReturnPressed: event => {
                                            if (!event.isAutoRepeat && enabled) less.click();
                                            event.accepted = true;
                                        }
                                        Keys.onEnterPressed: event => {
                                            if (!event.isAutoRepeat && enabled) less.click();
                                            event.accepted = true;
                                        }
                                    }
                                    Button {
                                        id: more
                                        objectName: "islandAddMinute"
                                        visible: !!island.timer && !island.timer.finished
                                        implicitHeight: 48
                                        implicitWidth: 56
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 48
                                        enabled: visible && (island.timer.total === undefined || island.timer.total < 180 * 60)
                                        focusPolicy: Qt.StrongFocus
                                        Accessible.name: "타이머 1분 더하기"
                                        onPressed: island.restartRest()
                                        onActiveFocusChanged: if (activeFocus) { island.restartRest(); island.revealControl(more); }
                                        onClicked: island.timer.add(1)
                                        Keys.onReturnPressed: event => {
                                            if (!event.isAutoRepeat && enabled) more.click();
                                            event.accepted = true;
                                        }
                                        Keys.onEnterPressed: event => {
                                            if (!event.isAutoRepeat && enabled) more.click();
                                            event.accepted = true;
                                        }
                                        background: ActionSurface { id: moreSurface; control: more }
                                        contentItem: Label {
                                            transform: Translate { x: moreSurface.contentOffsetX; y: moreSurface.contentOffset }
                                            text: "+1분"
                                            color: island.faint
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                            textWeight: Font.DemiBold
                                        }
                                    }
                                    RoundButton {
                                        id: repeatTimer
                                        objectName: "islandTimerRepeat"
                                        visible: !!island.timer && island.timer.finished === true && island.timer.canRepeat === true
                                        implicitWidth: 76
                                        solid: true
                                        text: "다시"
                                        Accessible.name: visible ? island.clock(island.timer.total) + " 타이머 다시 시작" : text
                                        function activate() {
                                            const restoreFocus = activeFocus;
                                            if (island.timer.repeatCompleted() && restoreFocus)
                                                Qt.callLater(() => {
                                                    if (island.expanded && islandPause.visible && islandPause.enabled)
                                                        islandPause.forceActiveFocus(Qt.TabFocusReason);
                                                });
                                        }
                                        onClicked: activate()
                                        Keys.onReturnPressed: event => {
                                            if (!event.isAutoRepeat) repeatTimer.click();
                                            event.accepted = true;
                                        }
                                        Keys.onEnterPressed: event => {
                                            if (!event.isAutoRepeat) repeatTimer.click();
                                            event.accepted = true;
                                        }
                                    }
                                    RoundButton {
                                        id: islandPause
                                        objectName: "islandTimerPause"
                                        visible: !!island.timer && !island.timer.finished && typeof island.timer.togglePause === "function"
                                        symbol: island.timer && island.timer.paused ? "play" : "pause"
                                        // Pause leads, as in the control center and the media controls.
                                        solid: true
                                        Accessible.name: island.timer && island.timer.paused ? "타이머 계속" : "타이머 일시 정지"
                                        onClicked: island.timer.togglePause()
                                    }
                                    RoundButton {
                                        objectName: "islandTimerCancel"
                                        symbol: "dismiss"
                                        // Cancelling is not the main action unless it is the only one left.
                                        solid: !!island.timer && island.timer.finished === true && island.timer.canRepeat !== true
                                        Accessible.name: island.timer && island.timer.finished ? "타이머 완료 지우기" : "타이머 취소"
                                        onClicked: island.timer.cancel()
                                    }
                                }
                            }
                        }
                        Rectangle {
                            visible: island.hasTimer && island.hasMedia
                            Layout.fillWidth: true
                            implicitHeight: 1
                            color: Qt.rgba(island.text.r, island.text.g, island.text.b, 0.16)
                        }
                        Loader {
                            id: mediaSection
                            objectName: "islandMediaSection"
                            Layout.fillWidth: true
                            visible: island.hasMedia
                            active: false
                            // Construct before an opening gesture needs the measured height.
                            // Retain controls across transient feedback and activity changes.
                            Component.onCompleted: if (island.hasMedia) active = true
                            Connections {
                                target: island
                                function onHasMediaChanged() {
                                    if (island.hasMedia) mediaSection.active = true;
                                }
                            }
                            sourceComponent: ColumnLayout {
                                readonly property alias seekEditing: mediaSeek.editing
                                spacing: 8
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 12
                                    MediaArtwork {
                                        objectName: "islandArtwork"
                                        theme: island.theme
                                        artworkUrl: island.media ? (island.media.artworkUrl || "") : ""
                                        title: island.media ? island.media.title : ""
                                        active: island.expanded && island.hasMedia && island.presentationVisible
                                        foreground: island.text
                                        visible: mode !== "off"
                                        Layout.preferredWidth: activities.width < 280 ? 56 : 64
                                        Layout.preferredHeight: Layout.preferredWidth
                                        Layout.alignment: Qt.AlignTop
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 4
                                        Label {
                                            id: trackTitle
                                            objectName: "islandMediaTitle"
                                            Layout.fillWidth: true
                                            text: island.media ? island.media.title : ""
                                            textWeight: Font.Bold
                                            font.pixelSize: 15
                                            wrapMode: Text.Wrap
                                            maximumLineCount: 2
                                            Accessible.role: Accessible.StaticText
                                            ToolTip.visible: titlePointer.hovered && truncated
                                            ToolTip.text: text
                                            ToolTip.delay: 600
                                            HoverHandler { id: titlePointer }
                                        }
                                        Label {
                                            Layout.fillWidth: true
                                            text: island.media ? (island.media.artist || "") : ""
                                            visible: text !== ""
                                            color: island.faint
                                            font.pixelSize: 13
                                        }
                                        Label {
                                            objectName: "islandMediaAlbum"
                                            Layout.fillWidth: true
                                            visible: text !== ""
                                            text: island.media ? (island.media.album || "") : ""
                                            color: island.faint
                                            font.pixelSize: 13
                                        }
                                    }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    Label {
                                        Layout.fillWidth: true
                                        text: island.media ? (island.media.identity || "미디어") : ""
                                        color: island.faint
                                        font.pixelSize: 12
                                    }
                                    MediaRoundButton {
                                        objectName: "islandPlayerNext"
                                        visible: !!island.media && island.media.playerCount > 1
                                        symbol: "swap"
                                        Accessible.name: "다른 플레이어 선택"
                                        transportCommand: "cyclePlayer"
                                    }
                                    MediaRoundButton {
                                        objectName: "islandPlayerOpen"
                                        visible: !!island.media && island.media.canRaise === true
                                        symbol: "apps"
                                        Accessible.name: (island.media ? island.media.identity : "재생기") + " 열기"
                                        transportCommand: "raisePlayer"
                                    }
                                }
                                MediaRoundButton {
                                    objectName: "islandPlayerSelectionMode"
                                    Layout.fillWidth: true
                                    visible: !!island.media && island.media.present === true
                                        && typeof island.media.togglePlayerSelection === "function"
                                    text: island.media && island.media.pinned === true ? "자동 선택" : "재생기 고정"
                                    Accessible.name: text
                                    Accessible.description: island.media && island.media.pinned === true
                                        ? "선택한 재생기를 계속 표시하고 있습니다." : "재생 중인 앱을 자동으로 선택합니다."
                                    transportCommand: "togglePlayerSelection"
                                    Keys.onReturnPressed: event => {
                                        event.accepted = true;
                                        if (!event.isAutoRepeat && enabled) click();
                                    }
                                    Keys.onEnterPressed: event => {
                                        event.accepted = true;
                                        if (!event.isAutoRepeat && enabled) click();
                                    }
                                }
                                MediaSeekBar {
                                    id: mediaSeek
                                    objectName: "islandMediaSeek"
                                    visible: !!island.media && island.media.duration > 0 && island.media.positionSupported === true
                                    Layout.fillWidth: true
                                    theme: island.theme
                                    media: island.media
                                    foreground: island.text
                                    secondary: island.faint
                                    onInteracted: island.restartRest()
                                    onControlFocused: control => island.revealControl(control)
                                }
                                GridLayout {
                                    readonly property bool narrow: activities.width < 272
                                    Layout.alignment: Qt.AlignHCenter
                                    columns: narrow ? 3 : 5
                                    columnSpacing: 8
                                    rowSpacing: 8
                                    MediaRoundButton {
                                        objectName: "islandMediaPrevious"
                                        Layout.row: 0
                                        Layout.column: parent.narrow ? 0 : 1
                                        symbol: "skip-back"
                                        enabled: !!island.media && island.media.canPrevious === true
                                        Accessible.name: "이전 곡"
                                        transportCommand: "previous"
                                    }
                                    MediaRoundButton {
                                        objectName: "islandMediaToggle"
                                        Layout.row: 0
                                        Layout.column: parent.narrow ? 1 : 2
                                        symbol: island.media && island.media.playing ? "pause" : "play"
                                        solid: true
                                        enabled: !!island.media && island.media.canToggle === true
                                        Accessible.name: island.media && island.media.playing ? "미디어 일시 정지" : "미디어 재생"
                                        transportCommand: "toggle"
                                    }
                                    MediaRoundButton {
                                        objectName: "islandMediaNext"
                                        Layout.row: 0
                                        Layout.column: parent.narrow ? 2 : 3
                                        symbol: "skip-next"
                                        enabled: !!island.media && island.media.canNext === true
                                        Accessible.name: "다음 곡"
                                        transportCommand: "next"
                                    }
                                    MediaRoundButton {
                                        objectName: "islandMediaSeekBack"
                                        Layout.row: parent.narrow ? 1 : 0
                                        Layout.column: 0
                                        text: "−" + island.seekStep + "초"
                                        enabled: !!island.media && island.media.canSeek === true
                                        Accessible.name: island.seekStep + "초 뒤로 이동"
                                        transportCommand: "seekBy"
                                        seconds: -island.seekStep
                                    }
                                    MediaRoundButton {
                                        objectName: "islandMediaSeekForward"
                                        Layout.row: parent.narrow ? 1 : 0
                                        Layout.column: parent.narrow ? 2 : 4
                                        text: "+" + island.seekStep + "초"
                                        enabled: !!island.media && island.media.canSeek === true
                                        Accessible.name: island.seekStep + "초 앞으로 이동"
                                        transportCommand: "seekBy"
                                        seconds: island.seekStep
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        // Both gestures sit over input areas of a fixed size, because the pill
        // under the finger changes size while they run. The pill clips them.
        component PullGesture: SwipeGesture {
            required property bool opening
            x: (pill.width - width) / 2
            width: island.widthLimit
            z: 2
            axis: Qt.Vertical
            direction: opening ? 1 : -1
            commitDistance: island.pullCommit
            minimumFlickDistance: 20
            visualSmoothing: islandMotion.resolved.gestureVelocitySmoothing
            distanceSensitivity: islandMotion.resolved.gestureDistanceSensitivity
            flickSensitivity: islandMotion.resolved.gestureFlickSensitivity
            deviceFactors: islandMotion.resolved.gestureDeviceFactors
            holdDuration: islandMotion.resolved.gestureHoldDuration
            onActiveChanged: {
                if (active) island.beginPull(opening, translation);
                else Qt.callLater(island.abandonPull);
            }
            onTranslationChanged: if (active) island.trackPull(translation)
            onCommitted: island.endPull(true, visualVelocity)
            onCanceled: island.endPull(false, visualVelocity)
        }
        PullGesture {
            id: openSwipe
            objectName: "islandPullDown"
            opening: true
            height: island.foldedHeight
            enabled: island.gesturesEnabled && island.active && island.presentationVisible && !island.expanded
        }
        // Swiping up anywhere on the opened island folds it. Activities that
        // scroll keep their own drag, and so does a control that is held.
        PullGesture {
            id: closeSwipe
            objectName: "islandSwipeUp"
            opening: false
            height: activityScroll.scrollable ? Math.min(island.openHeight, 14 + openHeader.height + 7) : island.openHeight
            enabled: island.gesturesEnabled && island.active && island.presentationVisible && island.expanded
                && activityScroll.interactionLocks === 0 && !island.mediaEditing
        }
    }

    // The notice's single action sits at the end of the folded pill, so
    // one tap does it without opening the island first.
    NoticeButton {
        id: noticeCompactButton
        objectName: "islandNoticeActionCompact"
        // The flat bar's input region extends below the pill between its rounded ends.
        visible: island.compactAction && island.presentationVisible
        enabled: island.active
        opacity: pill.opacity
        x: pill.x + pill.width - pill.radius - width
        y: pill.y
        implicitWidth: Math.max(48, actionMetrics.width + 32)
        implicitHeight: Math.max(48, pill.height)
        readonly property real inset: Math.max(4, (pill.height - 40) / 2)
        topInset: inset
        bottomInset: height - pill.height + inset
        topPadding: topInset
        bottomPadding: bottomInset
        focusPolicy: Qt.StrongFocus
        Accessible.name: island.noticeActionName || island.noticeAction
        background: ActionSurface { id: compactActionSurface; control: noticeCompactButton; solid: true }
        contentItem: Label {
            transform: Translate { x: compactActionSurface.contentOffsetX; y: compactActionSurface.contentOffset }
            text: island.noticeAction
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            textWeight: Font.DemiBold
            color: island.ground
        }
    }
}
