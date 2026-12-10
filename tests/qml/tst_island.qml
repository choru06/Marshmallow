// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Services.Mpris
import "shell" as Shell

Item {
    id: root
    width: 640
    height: 800
    QtObject {
        id: theme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color ink: "#493239"
        // MaterialSurface's decoration reads the complete palette even when
        // the island uses its own inverted fill and no decoration is visible.
        property color berry: "#934358"
        property color tint: "#f5d1d8"
        property bool isDark: false
        property bool highContrast: false
        property bool reduceTransparency: false
        property int glossStrength: 60
        property var surfaceOptics: ({})
        property string material: "milk"
        property string graphicsQuality: "balanced"
        property bool motionEnabled: false
        property bool reducedMotion: false
        property var motionOverrides: ({})
        property bool fades: false
        property real travel: 0
        property string fontFamily: "sans"
        property bool islandEnabled: true
        property bool islandShowTimer: true
        property bool islandShowMedia: true
        property bool islandShowVolume: true
        property bool islandShowNotices: true
        property string islandSize: "standard"
        property int islandWidth: 360
        property int islandAutoCollapseSeconds: 6
        property string mediaArtworkMode: "local"
        property int mediaSeekStep: 10
        function fontAxes(weight) { return {}; }
        function duration(ms) { return ms; }
    }
    QtObject {
        id: countdown
        property bool running: false
        property bool paused: false
        property bool finished: false
        property bool focus: false
        property bool lastWasFocus: false
        property bool lastWasRest: false
        property int total: 300
        readonly property bool canRepeat: finished && !running && !paused && !lastWasFocus && !lastWasRest
        property int repeatCalls: 0
        function repeatCompleted() {
            if (!canRepeat) return false;
            repeatCalls++;
            remaining = total;
            running = true;
            finished = false;
            return true;
        }
        readonly property bool canResetPaused: paused && !running && !finished && remaining < total
        function resetPaused() {
            if (!canResetPaused) return false;
            remaining = total;
            return true;
        }
        property int remaining: 300
        property real progress: 0.5
        readonly property bool canSubtractMinute: (running || paused) && remaining > 60 && total > 60
        function subtractMinute() {
            if (!canSubtractMinute) return false;
            total -= 60;
            remaining -= 60;
            return true;
        }
        function add(minutes) { remaining += minutes * 60; total += minutes * 60; }
        function togglePause() {
            if (paused) { running = true; paused = false; }
            else { paused = true; running = false; }
        }
        function cancel() { running = false; paused = false; finished = false; }
    }
    component Player: QtObject {
        property string dbusName: ""
        property string identity: "테스트 재생기"
        property string trackTitle: "긴 곡 제목과 한글 표시를 확인합니다"
        property string trackArtist: "마시멜로"
        property string trackAlbum: "작은 하루"
        property string trackArtUrl: ""
        property int uniqueId: 1
        property int playbackState: MprisPlaybackState.Playing
        readonly property bool isPlaying: playbackState === MprisPlaybackState.Playing
        property bool canTogglePlaying: true
        property bool canGoNext: true
        property bool canGoPrevious: true
        property bool canSeek: true
        property bool canRaise: true
        property bool positionSupported: true
        property bool lengthSupported: true
        property real length: 240
        property real position: 30
        property int toggles: 0
        property int nextCalls: 0
        property int previousCalls: 0
        property int raiseCalls: 0
        function togglePlaying() { toggles += 1; playbackState = isPlaying ? MprisPlaybackState.Paused : MprisPlaybackState.Playing; }
        function next() { nextCalls += 1; }
        function previous() { previousCalls += 1; }
        function seek(seconds) { position += seconds; }
        function raise() { raiseCalls += 1; }
    }
    Player { id: first; dbusName: "org.mpris.MediaPlayer2.first" }
    Player { id: second; dbusName: "org.mpris.MediaPlayer2.second"; identity: "다른 재생기" }
    Shell.MediaState { id: media }
    Component { id: sharedSpectrumFactory; Shell.SpectrumState {} }
    Component {
        id: idleIslandFactory
        // Explicit initial properties prevent the component's own theme/media
        // properties from shadowing fixture ids during dynamic construction.
        Shell.Island {}
    }
    Shell.Island { id: island; theme: theme; timer: countdown; media: media; x: 16; y: 16 }
    SignalSpy { id: noticeActions; target: island; signalName: "noticeActionTriggered" }
    // The owner's native window is sized from the island's own width and height.
    SignalSpy { id: ownerHeights; target: island; signalName: "heightChanged" }
    SignalSpy { id: ownerWidths; target: island; signalName: "widthChanged" }
    SignalSpy { id: pillHeights; target: island.body; signalName: "heightChanged" }
    QtObject {
        id: hostedTimer
        property bool running: false
        property bool paused: false
        property bool finished: false
        property bool lastWasFocus: false
        property int remaining: 60
        property real progress: 0
    }
    // Mirrors ScreenShell: the island's window is shown while the pill is
    // visible, and the island learns its presentation from that window.
    Item {
        id: hostedWindow
        x: 16; y: 400
        width: 400; height: 80
        visible: hosted.active || hosted.body.opacity > 0
        Shell.Island { id: hosted; theme: theme; timer: hostedTimer; presentationActive: hostedWindow.visible }
    }

    TestCase {
        name: "DynamicIsland"
        when: windowShown
        function init() {
            theme.islandSize = "standard";
            theme.material = "milk";
            theme.graphicsQuality = "balanced";
            theme.highContrast = false;
            theme.reduceTransparency = false;
            theme.glossStrength = 60;
            theme.surfaceOptics = {};
            theme.islandEnabled = true;
            theme.islandShowTimer = true;
            theme.islandShowMedia = true;
            theme.islandShowVolume = true;
            theme.islandShowNotices = true;
            theme.islandAutoCollapseSeconds = 6;
            theme.motionEnabled = false;
            theme.reducedMotion = false;
            theme.fades = false;
            theme.travel = 0;
            theme.motionOverrides = {};
            countdown.cancel();
            countdown.remaining = 300;
            countdown.total = 300;
            countdown.progress = 0.5;
            countdown.repeatCalls = 0;
            countdown.lastWasFocus = false;
            countdown.lastWasRest = false;
            Mpris.players.values = [];
            media.preferredInstance = null;
            media.recentInstance = null;
            media.playingAtChoice = [];
            media.lastShown = "";
            media.trackProgress = false;
            first.playbackState = MprisPlaybackState.Playing;
            second.playbackState = MprisPlaybackState.Playing;
            first.canTogglePlaying = true;
            first.canGoPrevious = true;
            first.canGoNext = true;
            first.canSeek = true;
            first.canRaise = true;
            first.position = 30;
            first.uniqueId = 1;
            first.trackArtUrl = "";
            theme.mediaSeekStep = 10;
            theme.mediaArtworkMode = "local";
            first.toggles = 0;
            first.nextCalls = 0;
            first.previousCalls = 0;
            first.raiseCalls = 0;
            island.notice = "";
            island.noticeAction = "";
            island.noticeActionName = "";
            island.noticeActionToken = null;
            noticeActions.clear();
            island.level = -1;
            island.pausedHideMs = 120000;
            island.availableWidth = 480;
            island.availableHeight = 640;
            island.compactHeight = 48;
            island.collapse();
            mouseMove(root, 620, 780);
            wait(20);
        }
        function openTimer() {
            countdown.running = true;
            mouseClick(findChild(island, "islandExpand"));
            tryCompare(island, "expanded", true);
            wait(20);
        }
        function test_activity_controls_are_lazy_and_keep_measured_layout() {
            const fresh = createTemporaryObject(idleIslandFactory, root,
                {theme: theme, timer: countdown, media: media});
            verify(fresh !== null);
            const timerLoader = findChild(fresh, "islandTimerSection");
            const mediaLoader = findChild(fresh, "islandMediaSection");
            verify(timerLoader !== null && mediaLoader !== null);
            compare(timerLoader.item, null);
            compare(mediaLoader.item, null);
            verify(!fresh.mediaEditing);
            countdown.running = true;
            tryVerify(() => timerLoader.item !== null);
            compare(mediaLoader.item, null);
            const timerItem = timerLoader.item;
            tryVerify(() => fresh.openHeight > fresh.foldedHeight);
            verify(!fresh.expanded, "the target height is prepared before a pull");
            fresh.expand();
            tryVerify(() => findChild(fresh, "islandTimerCancel").visible);
            fresh.collapse();
            Mpris.players.values = [first];
            tryVerify(() => mediaLoader.item !== null);
            const mediaItem = mediaLoader.item;
            const seek = findChild(fresh, "islandMediaSeek");
            verify(seek !== null);
            tryVerify(() => fresh.openHeight > fresh.foldedHeight);
            Mpris.players.values = [];
            tryCompare(fresh, "hasMedia", false);
            compare(mediaLoader.item, mediaItem);
            verify(!mediaLoader.visible);
            countdown.cancel();
            tryCompare(fresh, "hasTimer", false);
            compare(timerLoader.item, timerItem);
            Mpris.players.values = [first];
            tryCompare(fresh, "hasMedia", true);
            compare(mediaLoader.item, mediaItem);
            compare(findChild(fresh, "islandMediaSeek"), seek);
        }
        function test_size_presets_and_label_font() {
            openTimer();
            const normal = Qt.size(island.openWidth, island.openHeight);
            const folded = island.foldedWidth;
            theme.islandSize = "compact";
            verify(island.openWidth < normal.width && island.openHeight < normal.height);
            verify(island.foldedWidth < folded);
            theme.islandSize = "large";
            verify(island.openWidth > normal.width && island.openHeight > normal.height);
            verify(island.foldedWidth > folded);
            island.availableWidth = 280;
            compare(island.openWidth, 280);
            Mpris.players.values = [first];
            tryVerify(() => findChild(island, "islandMediaTitle") !== null);
            for (const name of ["islandCompactLabel", "islandTimerClock", "islandMediaTitle", "islandMediaAlbum"])
                compare(findChild(island, name).font.family, theme.fontFamily);
        }
        function test_kinetic_island_retargets_and_settles_on_accessibility_change() {
            theme.motionEnabled = true;
            theme.travel = 12;
            theme.fades = true;
            theme.motionOverrides = {islandContentBlend: 1, ambientFactor: 2};
            countdown.running = true;
            wait(100);
            island.expand();
            tryCompare(island, "kineticMorphing", true);
            wait(80);
            verify(island.displayWidth > 0 && island.displayHeight > 0);
            const before = island.body.width;
            island.availableWidth = Math.max(120, before - 10);
            wait(20);
            verify(island.body.width <= island.availableWidth + 0.001);
            verify(island.morphing);
            island.collapse();
            wait(20);
            verify(island.compactOpacity >= 0 && island.compactOpacity <= 1);
            verify(island.expandedOpacity >= 0 && island.expandedOpacity <= 1);
            theme.reducedMotion = true;
            tryCompare(island, "morphing", false);
            fuzzyCompare(island.body.width, island.targetWidth, 0.001);
            fuzzyCompare(island.body.height, island.targetHeight, 0.001);
            compare(island.compactOpacity, 1);
            compare(island.expandedOpacity, 0);
        }
        function test_opening_stretches_the_pill_in_place_and_resizes_the_owner_once() {
            theme.motionEnabled = true;
            theme.travel = 12;
            theme.fades = true;
            countdown.running = true;
            wait(50);
            island.finishMotion();
            compare(island.moving, true);
            const folded = island.body.height;
            const top = island.body.mapToItem(root, 0, 0).y;
            for (const opening of [true, false]) {
                ownerHeights.clear();
                ownerWidths.clear();
                pillHeights.clear();
                const paintedHeight = island.body.height;
                if (opening) island.expand(); else island.collapse();
                if (!opening) {
                    compare(island.body.height, paintedHeight, "collapse preserves the painted starting height");
                    verify(island.height >= paintedHeight, "the owner contains the open pill before the next frame");
                }
                compare(island.sizeHeld, true, "the size is held from the first evaluation");
                // Laying the opened controls out can move the target more than
                // once before the first frame; nothing after that may.
                verify(ownerHeights.count <= 2 && ownerWidths.count <= 2,
                       "before the first frame: " + ownerHeights.count + " heights, " + ownerWidths.count + " widths");
                wait(0);
                ownerHeights.clear();
                ownerWidths.clear();
                // Input goes straight to where the pill will be.
                compare(island.inputHeight, island.targetHeight);
                compare(island.inputWidth, island.targetWidth);
                tryVerify(() => island.body.height > folded + 4 && island.contentMix > 0.05 && island.contentMix < 0.95);
                compare(island.body.mapToItem(root, 0, 0).y, top, "the pill grows down from its own top edge");
                verify(island.height >= island.body.height && island.width >= island.body.width);
                // The two layouts trade places by size and position.
                verify(island.expandedScale >= 0.92 && island.expandedScale < 1);
                verify(island.expandedShift < 0);
                verify(island.compactScale < 1 && island.compactShift > 0);
                tryCompare(island, "morphing", false, 3000);
                tryCompare(island, "contentMix", opening ? 1 : 0, 3000);
                verify(pillHeights.count > 2, "the pill itself moved through " + pillHeights.count + " heights");
                compare(ownerHeights.count, 1, "the owner takes its settled height once, at the end");
                compare(ownerWidths.count, 1, "and its settled width once");
                compare(island.height, island.targetHeight);
                compare(island.width, island.targetWidth);
                compare(island.inputHeight, island.body.height);
            }
            compare(island.expandedScale, 0.92);
            compare(island.compactScale, 1);
            compare(island.compactShift, 0);
        }
        function test_textured_island_holds_cached_finish_during_morph() {
            theme.material = "pudding";
            theme.motionEnabled = true;
            theme.travel = 12;
            theme.fades = true;
            countdown.running = true;
            wait(100);
            island.finishMotion();
            const finish = findChild(island.body, "materialFinish");
            tryVerify(() => finish.visible && finish.available && finish.width > 0);
            wait(100);
            island.expand();
            tryVerify(() => island.morphing && finish.holdRaster);
            // Numbers, not the size itself: a size read from a property stays live.
            const cachedWidth = finish.rasterSize.width, cachedHeight = finish.rasterSize.height;
            tryVerify(() => Math.abs(island.body.height - cachedHeight) > 3);
            compare(finish.rasterSize.width, cachedWidth, "expanding pill reuses its finish texture");
            compare(finish.rasterSize.height, cachedHeight, "expanding pill reuses its finish texture");
            tryCompare(island, "morphing", false, 3000);
            tryCompare(finish, "holdRaster", false);
            tryVerify(() => Math.abs(finish.width - island.body.width) < 0.001
                         && Math.abs(finish.height - island.body.height) < 0.001);
            island.collapse();
            tryVerify(() => island.morphing && finish.holdRaster);
            // Numbers, not the size itself: a size read from a property stays live.
            const openedWidth = finish.rasterSize.width, openedHeight = finish.rasterSize.height;
            tryVerify(() => Math.abs(island.body.height - openedHeight) > 3);
            compare(finish.rasterSize.width, openedWidth, "closing pill reuses its finish texture");
            compare(finish.rasterSize.height, openedHeight, "closing pill reuses its finish texture");
            theme.reducedMotion = true;
            tryCompare(island, "morphing", false);
            tryCompare(finish, "holdRaster", false);
            tryVerify(() => Math.abs(finish.width - island.body.width) < 0.001
                         && Math.abs(finish.height - island.body.height) < 0.001);
        }

        function test_reduced_motion_opens_without_scale_or_travel() {
            theme.motionEnabled = true;
            theme.travel = 12;
            theme.fades = true;
            theme.reducedMotion = true;
            countdown.running = true;
            wait(50);
            ownerHeights.clear();
            island.expand();
            compare(island.moving, false);
            compare(island.sizeHeld, false);
            compare(island.expandedScale, 1);
            compare(island.compactScale, 1);
            compare(island.expandedShift, 0);
            compare(island.compactShift, 0);
            tryCompare(island, "morphing", false);
            compare(island.body.height, island.targetHeight);
            compare(island.height, island.targetHeight);
            verify(ownerHeights.count <= 1);
        }
        function test_owner_window_follows_pill_without_binding_loop() {
            // The runner fails on QML warnings, including binding loops on opacity.
            for (const motion of [false, true]) {
                theme.motionEnabled = motion;
                compare(hostedWindow.visible, false);
                hostedTimer.running = true;
                compare(hostedWindow.visible, true);
                tryCompare(hosted.body, "opacity", 1, 2000);
                hostedTimer.running = false;
                tryCompare(hostedWindow, "visible", false, 2000);
                compare(hosted.body.opacity, 0);
            }
        }
        function test_held_action_keeps_the_activities_still_and_the_pill_in_place() {
            openTimer();
            tryCompare(island, "morphing", false);
            const more = findChild(island, "islandAddMinute");
            const scroll = findChild(island, "islandScroll");
            const width = island.body.width, height = island.body.height;
            mousePress(more, 30, 24);
            compare(scroll.interactionLocks, 1);
            compare(scroll.interactive, false);
            verify(more.activeFocus);
            verify(more.width >= 48 && more.height >= 48);
            compare(island.body.width, width);
            compare(island.body.height, height);
            mouseRelease(more, 30, 24);
            compare(scroll.interactionLocks, 0);
            compare(countdown.remaining, 360);
        }
        function livelyTimer() {
            theme.motionEnabled = true;
            theme.travel = 12;
            theme.fades = true;
            countdown.running = true;
            wait(50);
            island.finishMotion();
            compare(island.moving, true);
        }
        // Drags from a point of the pill, pausing before release so the
        // result depends on the distance and never on a leftover flick.
        function pullPill(x, y, dy, check) {
            const pill = island.body;
            const start = pill.mapToItem(root, x, y);
            mousePress(root, start.x, start.y);
            const steps = Math.max(2, Math.ceil(Math.abs(dy) / 12));
            for (let step = 1; step <= steps; ++step)
                mouseMove(root, start.x, start.y + dy * step / steps, 16);
            wait(160);
            if (check) check();
            mouseRelease(root, start.x, start.y + dy);
        }
        function test_pulling_the_folded_pill_down_opens_it_under_the_finger() {
            livelyTimer();
            const folded = island.body.height, narrow = island.body.width;
            const top = island.body.mapToItem(root, 0, 0).y;
            ownerHeights.clear();
            pullPill(narrow / 2, folded / 2, 96, () => {
                compare(island.pulling, true);
                compare(island.expanded, false, "nothing opens before the finger lifts");
                verify(island.pullProgress > 0.1 && island.pullProgress < 1);
                verify(island.body.height > folded + 40, "the pill grew with the finger: " + island.body.height);
                verify(island.body.width > narrow);
                fuzzyCompare(island.contentMix, island.pullProgress, 0.001);
                compare(island.body.mapToItem(root, 0, 0).y, top, "it grows down from its own top edge");
                compare(island.sizeHeld, true);
                compare(island.inputHeight, island.foldedHeight, "input stays where the pill rests");
                verify(island.height >= island.openHeight, "the owner already has room for the opened island");
                compare(ownerHeights.count, 1, "the owner was resized once for the whole pull");
            });
            compare(island.pulling, false);
            compare(island.expanded, true);
            tryCompare(island, "morphing", false, 3000);
            tryCompare(island, "contentMix", 1, 3000);
            compare(island.body.height, island.openHeight);
            compare(island.body.width, island.openWidth);
            compare(island.height, island.targetHeight);
        }
        function test_overpull_releases_from_bounded_dimensions() {
            livelyTimer();
            island.beginPull(true, 0);
            island.trackPull(island.pullSpan + 120);
            verify(island.body.height > island.openHeight && island.body.height <= island.openHeight + 16);
            verify(island.body.width > island.openWidth && island.body.width <= island.openWidth + 10);
            island.endPull(true, 240);
            tryCompare(island, "kineticMorphing", true);
            tryCompare(island, "morphing", false);
            compare(island.body.height, island.openHeight);
            compare(island.body.width, island.openWidth);
        }
        function test_a_short_pull_springs_back_and_a_tap_still_opens() {
            livelyTimer();
            const folded = island.body.height, narrow = island.body.width;
            pullPill(narrow / 2, folded / 2, 48, () => {
                compare(island.pulling, true);
                verify(island.body.height > folded);
            });
            compare(island.expanded, false);
            compare(island.pulling, false);
            tryCompare(island, "morphing", false, 3000);
            tryCompare(island, "contentMix", 0, 3000);
            compare(island.body.height, folded);
            compare(island.body.width, narrow);
            compare(island.height, island.targetHeight);
            mouseClick(findChild(island, "islandExpand"));
            compare(island.expanded, true);
        }
        function test_swiping_the_opened_island_up_folds_it_under_the_finger() {
            livelyTimer();
            island.expand();
            tryCompare(island, "morphing", false, 3000);
            tryCompare(island, "contentMix", 1, 3000);
            const opened = island.body.height;
            // Not far enough: it opens again.
            pullPill(60, 24, -48, () => {
                compare(island.pulling, true);
                verify(island.body.height < opened);
            });
            compare(island.expanded, true);
            tryCompare(island, "morphing", false, 3000);
            compare(island.body.height, opened);
            tryCompare(island, "contentMix", 1, 3000);
            // From a quiet part of the body, far enough: it folds.
            const label = findChild(island, "islandTimerClock").mapToItem(island.body, 20, 12);
            pullPill(label.x, label.y, -110, () => {
                compare(island.pulling, true);
                compare(island.expanded, true, "nothing folds before the finger lifts");
                verify(island.body.height < opened - 40);
                verify(island.contentMix > 0 && island.contentMix < 1);
            });
            compare(island.expanded, false);
            tryCompare(island, "morphing", false, 3000);
            tryCompare(island, "contentMix", 0, 3000);
            compare(island.body.height, island.foldedHeight);
        }
        function test_a_flick_hands_its_speed_to_the_morph() {
            livelyTimer();
            const pill = island.body;
            const start = pill.mapToItem(root, pill.width / 2, pill.height / 2);
            mousePress(root, start.x, start.y);
            for (let step = 1; step <= 4; ++step) mouseMove(root, start.x, start.y + step * 10, 8);
            mouseRelease(root, start.x, start.y + 40);
            compare(island.expanded, true, "a quick short pull is enough");
            wait(0);
            compare(island.kineticMorphing, true, "the release continues as one kinetic morph");
            tryCompare(island, "morphing", false, 3000);
            compare(island.body.height, island.openHeight);
        }
        function test_pull_gestures_respect_reduced_motion_the_switch_and_held_controls() {
            livelyTimer();
            theme.reducedMotion = true;
            wait(20);
            const folded = island.body.height;
            pullPill(island.body.width / 2, folded / 2, 96, () => {
                compare(island.body.height, folded, "reduced motion draws no live pull");
            });
            compare(island.expanded, true, "but the gesture still opens it");
            island.collapse();
            theme.reducedMotion = false;
            tryCompare(island, "morphing", false, 3000);
            island.gesturesEnabled = false;
            pullPill(island.body.width / 2, folded / 2, 96, () => compare(island.pulling, false));
            compare(island.expanded, false);
            island.gesturesEnabled = true;
            island.expand();
            tryCompare(island, "morphing", false, 3000);
            // A held control keeps the island open, however the finger moves.
            const more = findChild(island, "islandAddMinute");
            const at = more.mapToItem(island.body, 30, 24);
            pullPill(at.x, at.y, -110, () => compare(island.pulling, false));
            compare(island.expanded, true);
            tryCompare(findChild(island, "islandScroll"), "interactionLocks", 0);
            pullPill(60, 24, -110);
            compare(island.expanded, false, "the next swipe from the header still folds it");
        }
        function test_compact_timer_dial_reads_progress_without_resizing() {
            countdown.progress = 0.25;
            countdown.running = true;
            const loader = findChild(island, "islandCompactTimerDial");
            const glyph = findChild(island, "islandCompactGlyph");
            const button = findChild(island, "islandExpand");
            tryVerify(() => loader.item !== null && loader.visible);
            compare(glyph.visible, false);
            compare(loader.item.pose.sweep, 90);
            compare(button.Accessible.description, "경과 25%");
            const width = island.targetWidth;
            const height = island.targetHeight;
            countdown.progress = 0.75;
            tryVerify(() => button.Accessible.description === "경과 75%");
            compare(loader.item.pose.sweep, 270);
            compare(island.targetWidth, width);
            compare(island.targetHeight, height);
            theme.reducedMotion = true;
            island.compactHeight = 32;
            tryCompare(island, "targetHeight", 32);
            compare(loader.item.width, 18);
            compare(loader.item.height, 18);
            countdown.togglePause();
            tryVerify(() => loader.item !== null && loader.item.pose.paused);
            compare(loader.item.pose.sweep, 270);
            compare(island.primaryKind, "timer");
            countdown.progress = NaN;
            tryVerify(() => loader.item === null && glyph.visible);
            compare(button.Accessible.description, "");
            countdown.progress = 0.5;
            tryVerify(() => loader.item !== null);
            countdown.finished = true;
            tryCompare(island, "primaryKind", "finished");
            tryVerify(() => loader.item === null && glyph.visible);
            island.compactHeight = 48;
        }
        function test_compact_timer_ring_preserves_small_readings_and_final_gap() {
            countdown.progress = 0;
            countdown.running = true;
            const loader = findChild(island, "islandCompactTimerDial");
            tryVerify(() => loader.item !== null);
            const dial = loader.item;
            const bead = findChild(dial, "timerDialBead");
            const arc = findChild(dial, "timerDialArc");
            const full = findChild(dial, "timerDialFull");
            verify(bead && arc && full);
            verify(!bead.visible && !arc.visible && !full.visible);
            countdown.progress = 0.01;
            tryVerify(() => bead.visible && !arc.visible);
            verify(bead.width > 0 && bead.width < 2);
            countdown.progress = 0.5;
            tryVerify(() => arc.visible && !bead.visible);
            verify(dial.arcPose.sweep < 180);
            countdown.progress = 0.999;
            verify(arc.visible && !full.visible);
            countdown.progress = 1;
            tryVerify(() => full.visible && !arc.visible);
            compare(dial.width, 18);
            compare(dial.height, 18);
            theme.reducedMotion = true;
            compare(dial.arcPose.kind, "full");
        }
        function test_compact_timer_dial_defers_to_other_feedback_and_keeps_exit_reading() {
            countdown.progress = 0.4;
            countdown.running = true;
            const loader = findChild(island, "islandCompactTimerDial");
            tryVerify(() => loader.item !== null);
            island.notice = "파일을 저장했습니다";
            tryCompare(island, "primaryKind", "notice");
            tryCompare(loader, "item", null);
            countdown.progress = 0.6;
            island.notice = "";
            tryVerify(() => loader.item !== null);
            compare(loader.item.pose.sweep, 216);
            countdown.cancel();
            // TimerState clears remaining/total after ceasing to be active.
            // The outgoing presentation must keep its last real reading.
            countdown.progress = 0;
            compare(island.shownKind, "timer");
            compare(island.compactTimerDial.fraction, 0.6);
            countdown.running = true;
            tryVerify(() => loader.item !== null);
            compare(loader.item.pose.sweep, 0);
            island.expand();
            tryVerify(() => !loader.active);
            island.collapse();
            tryVerify(() => loader.item !== null);
        }
        function test_ticking_text_uses_tabular_figures() {
            countdown.running = true;
            wait(20);
            compare(findChild(island, "islandCompactLabel").font.features["tnum"], 1);
            compare(findChild(island, "islandTimerClock").font.features["tnum"], 1);
        }
        function test_finished_timer_has_distinct_feedback_and_repeats_cleanly() {
            countdown.running = true;
            countdown.finished = false;
            countdown.progress = 0.5;
            compare(island.compactSymbol, "timer");
            countdown.running = false;
            countdown.finished = true;
            compare(island.primaryKind, "finished");
            compare(island.compactSymbol, "check");
            compare(island.compactLabel, "타이머 끝");
            const glyph = findChild(island, "islandCompactGlyph");
            verify(String(glyph.source).endsWith("/check.svg"));
            island.level = 80;
            compare(island.compactSymbol, "check", "volume cannot displace completion");
            island.expand();
            tryVerify(() => {
                const progress = findChild(island, "islandTimerProgress");
                return progress !== null && progress.visible;
            });
            const progress = findChild(island, "islandTimerProgress");
            compare(progress.progress, 1, "finished overrides a stale progress sample");
            const repeat = findChild(island, "islandTimerRepeat");
            tryVerify(() => repeat !== null && repeat.visible);
            repeat.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(countdown.finished, false);
            compare(countdown.running, true);
            compare(progress.progress, 0.5, "running restores the reported sample");
            island.level = -1;
            compare(island.compactSymbol, "timer");
        }
        function test_expanded_timer_sugar_track_and_accessibility_fallback() {
            openTimer();
            const track = findChild(island, "islandTimerProgress");
            verify(track);
            const fill = findChild(track, "islandProgressFill");
            const glaze = findChild(track, "islandProgressGlaze");
            verify(fill && glaze);
            compare(track.height, 8);
            countdown.progress = 0;
            compare(fill.width, 0);
            verify(!fill.visible && !glaze.visible);
            countdown.progress = 0.5;
            fuzzyCompare(fill.width, track.width / 2, 0.01);
            verify(glaze.visible);
            theme.glossStrength = 0;
            verify(!glaze.visible);
            theme.glossStrength = 60;
            verify(glaze.visible);
            theme.surfaceOptics = {control:{glossStrength:0}};
            verify(glaze.visible);
            theme.surfaceOptics = {panel:{glossStrength:0}};
            verify(!glaze.visible);
            theme.surfaceOptics = {panel:{glossStrength:100}};
            verify(glaze.visible);
            fuzzyCompare(glaze.opacity, 0.25, 0.001);
            fuzzyCompare(fill.width, track.width / 2, 0.01);
            theme.surfaceOptics = {panel:{glossStrength:-1}};
            fuzzyCompare(glaze.opacity, 0.15, 0.001);
            theme.graphicsQuality = "simple";
            verify(!glaze.visible);
            theme.graphicsQuality = "balanced";
            theme.highContrast = true;
            compare(track.border.width, 1);
            verify(!glaze.visible);
            theme.highContrast = false;
            theme.reduceTransparency = true;
            compare(track.border.width, 1);
            verify(!glaze.visible);
            countdown.progress = NaN;
            verify(!track.visible);
            countdown.finished = true;
            compare(fill.width, track.width);
        }
        function test_timer_pause_add_resume_and_cancel() {
            openTimer();
            const pause = findChild(island, "islandTimerPause");
            const add = findChild(island, "islandAddMinute");
            const cancel = findChild(island, "islandTimerCancel");
            for (const button of [pause, add, cancel]) verify(button.width >= 48 && button.height >= 48);
            verify(pause.solid && !cancel.solid, "pause leads while the timer runs");
            mouseClick(pause);
            compare(countdown.paused, true);
            compare(island.hasTimer, true, "paused timers remain available");
            mouseClick(add);
            compare(countdown.remaining, 360);
            mouseClick(pause);
            compare(countdown.running, true);
            countdown.finished = true;
            verify(cancel.solid, "clearing a finished timer is the only action left");
            countdown.finished = false;
            mouseClick(cancel);
            compare(island.active, false);
            compare(island.expanded, false);
        }
        function test_reset_paused_timer_from_island() {
            openTimer();
            const reset = findChild(island,"islandTimerResetPaused");
            const pause = findChild(island,"islandTimerPause");
            verify(!reset.visible);
            mouseClick(pause);
            countdown.remaining = 60;
            tryVerify(() => reset.visible && reset.enabled && reset.width >= 48 && reset.height >= 48);
            reset.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(countdown.remaining,countdown.total);
            verify(countdown.paused && !countdown.running);
            verify(!reset.enabled);
            verify(pause.activeFocus);
        }
        function test_island_timer_subtract_minute_and_keyboard() {
            openTimer();
            const less = findChild(island,"islandSubtractMinute");
            tryVerify(() => less.visible && less.enabled && less.width >= 48 && less.height >= 48);
            less.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(countdown.remaining,240);
            compare(countdown.total,240);
            mouseClick(findChild(island,"islandTimerPause"));
            verify(countdown.paused);
            mouseClick(less);
            compare(countdown.remaining,180);
            countdown.remaining = 60;
            verify(!less.enabled);
            verify(!countdown.finished);
            mouseClick(findChild(island,"islandAddMinute"));
            compare(countdown.remaining,120);
            verify(less.enabled);
            island.availableWidth = 240;
            const add = findChild(island,"islandAddMinute");
            const cancel = findChild(island,"islandTimerCancel");
            const pause = findChild(island,"islandTimerPause");
            tryVerify(() => [less,add,pause,cancel].every(button =>
                button.width >= 48 && button.height >= 48
                && button.mapToItem(island.body,0,0).x >= 0
                && button.mapToItem(island.body,button.width,0).x <= island.body.width + 1));
        }
        function test_completed_plain_timer_repeats_in_island_and_restores_focus() {
            openTimer();
            countdown.total = 90;
            countdown.finished = true;
            countdown.running = false;
            wait(20);
            const repeat = findChild(island, "islandTimerRepeat");
            const pause = findChild(island, "islandTimerPause");
            const cancel = findChild(island, "islandTimerCancel");
            verify(repeat.visible && repeat.solid && !cancel.solid);
            verify(repeat.width >= 48 && repeat.height >= 48);
            compare(findChild(island, "islandTimerClock").text, "01:30 완료");
            repeat.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(countdown.repeatCalls, 1);
            compare(countdown.remaining, 90);
            verify(countdown.running && !countdown.finished && !repeat.visible);
            tryVerify(() => pause.activeFocus);
            countdown.lastWasFocus = true;
            countdown.finished = true;
            countdown.running = false;
            verify(!repeat.visible && cancel.solid);
        }
        function test_shared_spectrum_switch_and_output_removal() {
            const shared = createTemporaryObject(sharedSpectrumFactory, root);
            verify(shared !== null);
            try {
                theme.motionEnabled = true;
                theme.travel = 12;
                Mpris.players.values = [first];
                island.sharedSpectrum = shared;
                tryCompare(shared, "wanted", true);
                compare(shared.viewers.length, 1);
                tryVerify(() => findChild(island, "islandSpectrum") === null);
                const process = findChild(shared, "islandSpectrum");
                process.stdout.read('{"bars":[1,0.8,0.6,0.4,0.2,0]}');
                tryCompare(findChild(island, "islandMediaBar-0"), "height", 16);
                island.presentationActive = false;
                compare(shared.viewers.length, 0);
                compare(process.running, false);
                compare(island.spectrumLevels, []);
                island.presentationActive = true;
                tryCompare(shared, "wanted", true);
                island.sharedSpectrum = null;
                compare(shared.viewers.length, 0);
                compare(process.running, false);
                tryVerify(() => findChild(island, "islandSpectrum") !== null);
            } finally {
                island.sharedSpectrum = null;
                island.presentationActive = true;
            }
        }
        function test_folded_media_cover_never_reflows_the_title() {
            theme.reducedMotion = true;
            Mpris.players.values = [first];
            first.trackArtUrl = "";
            const artwork = findChild(island,"islandCompactArtwork");
            const glyph = findChild(island,"islandCompactGlyph");
            const slot = findChild(island,"islandCompactIconSlot");
            const label = findChild(island,"islandCompactLabel");
            for (const height of [48,32]) {
                island.compactHeight=height;
                tryCompare(slot,"width",24);
                verify(glyph.visible);
                wait(0);
                const origin=label.mapToItem(island.body,0,0);
                const width=label.width;
                const inputWidth=island.inputWidth;
                first.trackArtUrl=Qt.resolvedUrl("shell/icons/play.svg").toString();
                tryCompare(artwork,"showingArtwork",true,2000);
                verify(!glyph.visible);
                compare(slot.width,24);
                fuzzyCompare(label.mapToItem(island.body,0,0).x,origin.x,0.01);
                fuzzyCompare(label.width,width,0.01);
                compare(island.inputWidth,inputWidth);
                first.trackArtUrl="";
                tryCompare(glyph,"visible",true);
                fuzzyCompare(label.mapToItem(island.body,0,0).x,origin.x,0.01);
                fuzzyCompare(label.width,width,0.01);
            }
            island.presentationActive=false;
            compare(findChild(artwork,"mediaArtworkImage").source.toString(),"");
            island.presentationActive=true;
        }
        function test_folded_media_artwork_and_spectrum() {
            theme.motionEnabled = true;
            theme.travel = 12;
            island.spectrumCommand = ["fixture-spectrum", "--audio-spectrum"];
            Mpris.players.values = [first];
            const process = findChild(island, "islandSpectrum");
            tryCompare(process, "running", true);
            compare(process.command[0], "fixture-spectrum");
            const glyph = findChild(island, "islandCompactGlyph");
            const artwork = findChild(island, "islandCompactArtwork");
            verify(glyph.visible);
            first.trackArtUrl = Qt.resolvedUrl("shell/icons/play.svg").toString();
            tryCompare(artwork, "showingArtwork", true);
            compare(glyph.visible, false);
            island.presentationActive = false;
            compare(findChild(artwork,"mediaArtworkImage").source.toString(),"");
            island.presentationActive = true;
            tryCompare(artwork,"showingArtwork",true);
            tryCompare(process,"running",true);
            const bars = [];
            for (let i = 0; i < 6; ++i) bars.push(findChild(island, "islandMediaBar-" + i));
            const frame = [1, 0.8, 0.6, 0.4, 0.2, 0];
            process.stdout.read(JSON.stringify({bars: frame}));
            for (let i = 0; i < bars.length; ++i) {
                tryCompare(bars[i], "height", 3 + 13 * frame[i]);
                fuzzyCompare(bars[i].y + bars[i].height, 16, 0.001);
            }
            process.stdout.read('{"bars":[0,0,0,0,0,0]}');
            tryCompare(bars[0], "height", 3);
            process.stdout.read(JSON.stringify({bars: frame}));
            first.togglePlaying();
            compare(process.running, false);
            tryCompare(bars[0], "height", 3);
            first.trackArtUrl = "";
            tryCompare(glyph, "visible", true);
            first.togglePlaying();
            tryCompare(process, "running", true);
            theme.reducedMotion = true;
            compare(process.running, false);
            theme.reducedMotion = false;
            island.presentationActive = false;
            compare(process.running, false);
            island.presentationActive = true;
        }
        function test_media_pause_keeps_player_and_controls() {
            Mpris.players.values = [first, second];
            compare(media.player, first);
            island.expand();
            wait(20);
            mouseClick(findChild(island, "islandMediaToggle"));
            compare(first.toggles, 1);
            compare(media.player, first, "pausing must not switch to another playing app");
            compare(media.paused, true);
            compare(island.hasMedia, true);
            compare(island.expanded, true);
            mouseClick(findChild(island, "islandMediaToggle"));
            compare(media.playing, true);
            mouseClick(findChild(island, "islandPlayerNext"));
            compare(media.player, second);
            Mpris.players.values = [first];
            compare(media.player, first, "selection recovers when a player disappears");
        }
        function test_media_transport_does_not_redirect_a_held_button() {
            Mpris.players.values = [first, second];
            verify(media.selectPlayer(first.dbusName));
            island.expand();
            wait(30);
            const next = findChild(island, "islandMediaNext");
            const forward = findChild(island, "islandMediaSeekForward");
            const guard = findChild(next, "mediaActionGuard");
            verify(guard !== null);
            compare(guard.transportCommand, "next");
            compare(next.action, null, "the native Qt Button.action remains untouched");
            mousePress(next);
            verify(guard.held, "the actual button press was captured");
            verify(media.selectPlayer(second.dbusName));
            verify(guard.invalidated);
            mouseRelease(next);
            compare(first.nextCalls, 0);
            compare(second.nextCalls, 0, "the newly selected player must not be skipped");
            waitForRendering(island);
            mousePress(forward);
            second.uniqueId += 1;
            mouseRelease(forward);
            compare(second.position, 30, "the replacement track must not be sought");
            mouseClick(next);
            compare(second.nextCalls, 1);
            forward.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(second.position, 40);
        }
        function test_media_selection_mode_returns_to_automatic() {
            first.playbackState = MprisPlaybackState.Paused;
            Mpris.players.values = [first, second];
            island.expand();
            wait(30);
            const button = findChild(island, "islandPlayerSelectionMode");
            verify(button.visible && button.enabled);
            verify(button.width >= 48 && button.height >= 48);
            compare(button.text, "현재 재생기 고정");
            mouseClick(findChild(island, "islandPlayerNext"));
            compare(media.player, first);
            verify(media.pinned);
            compare(button.text, "고정 해제 · 자동 선택");
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(media.player, second);
            verify(!media.pinned);
            compare(button.activeFocus, true);
            compare(second.toggles, 0, "mode selection does not toggle playback");
        }
        function test_island_player_switch_does_not_redirect_a_held_press() {
            Mpris.players.values = [first, second];
            verify(media.selectPlayer(first.dbusName));
            island.expand();
            const swap = findChild(island, "islandPlayerNext");
            verify(swap !== null);
            const guard = findChild(swap, "mediaActionGuard");
            verify(guard !== null);
            tryVerify(() => swap.visible && swap.width >= 48 && guard.currentSnapshot?.player === first);
            wait(30);
            const point = swap.mapToItem(root, swap.width / 2, swap.height / 2);
            mouseMove(root, point.x, point.y);
            mousePress(root, point.x, point.y);
            verify(guard.held, "the actual player switch button captured the press at " + point
                + ", visible " + swap.visible + ", enabled " + swap.enabled + ", pressed " + swap.pressed);
            verify(media.selectPlayer(second.dbusName));
            verify(guard.invalidated);
            mouseRelease(root, point.x, point.y);
            compare(media.player, second);
            waitForRendering(island);
            mouseClick(swap);
            compare(media.player, first);
        }
        function test_media_capabilities_disable_unavailable_actions() {
            first.canGoPrevious = false;
            first.canGoNext = false;
            first.canTogglePlaying = false;
            first.canSeek = false;
            first.canRaise = false;
            Mpris.players.values = [first];
            island.expand();
            wait(20);
            for (const name of ["islandMediaPrevious", "islandMediaToggle", "islandMediaNext",
                               "islandMediaSeekBack", "islandMediaSeekForward", "mediaSeekSlider"])
                compare(findChild(island, name).enabled, false);
            compare(findChild(island, "islandPlayerOpen").visible, false);
            media.previous(); media.next(); media.toggle();
            compare(first.previousCalls, 0); compare(first.nextCalls, 0); compare(first.toggles, 0);
            first.playbackState = MprisPlaybackState.Stopped;
            compare(island.hasMedia, false);
        }
        function test_media_shortcuts_and_narrow_controls() {
            Mpris.players.values = [first];
            island.availableWidth = 260;
            island.expand();
            wait(30);
            for (const name of ["islandMediaPrevious", "islandMediaToggle", "islandMediaNext",
                               "islandMediaSeekBack", "islandMediaSeekForward"]) {
                const button = findChild(island, name);
                const point = button.mapToItem(island, 0, 0);
                verify(button.width >= 48 && button.height >= 48, name + " touch target");
                verify(point.x >= 0 && point.x + button.width <= island.width + 1, name + " fits narrow island");
            }
            const back = findChild(island, "islandMediaSeekBack");
            const toggle = findChild(island, "islandMediaToggle");
            verify(back.mapToItem(island, 0, 0).y > toggle.mapToItem(island, 0, 0).y,
                "seek steps wrap below transport controls on narrow screens");
            mouseClick(back);
            compare(first.position, 20);
            mouseClick(findChild(island, "islandPlayerOpen"));
            compare(first.raiseCalls, 1);
            // Reopening the compact island focuses the pane, even after a child
            // control held focus in the previous expanded session.
            island.collapse();
            mouseClick(findChild(island, "islandExpand"));
            keyClick(Qt.Key_Right);
            compare(first.position, 30);
            keyClick(Qt.Key_Left, Qt.ControlModifier);
            keyClick(Qt.Key_Right, Qt.ControlModifier);
            compare(first.previousCalls, 1);
            compare(first.nextCalls, 1);
            keyClick(Qt.Key_Space);
            compare(first.toggles, 1);
            compare(media.paused, true);
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(first.toggles, 2, "Space on the play button is not also handled by the pane");
            theme.mediaArtworkMode = "off";
            compare(findChild(island, "islandArtwork").visible, false);
            compare(findChild(island, "islandMediaAlbum").text, first.trackAlbum);
        }
        function test_opening_media_focuses_shortcuts_without_toggling_data() {
            return [{tag: "pointer", method: "pointer"}, {tag: "enter", method: "enter"},
                    {tag: "space", method: "space"}];
        }
        function test_opening_media_focuses_shortcuts_without_toggling(data) {
            Mpris.players.values = [first];
            const compact = findChild(island, "islandExpand");
            if (data.method === "pointer") mouseClick(compact);
            else {
                compact.forceActiveFocus(Qt.TabFocusReason);
                keyClick(data.method === "enter" ? Qt.Key_Return : Qt.Key_Space);
            }
            compare(island.expanded, true);
            compare(first.toggles, 0, "opening the island does not also pause the player");
            keyClick(Qt.Key_Space);
            compare(first.toggles, 1, "the freshly opened island receives its playback shortcut");
            const slider = findChild(island, "mediaSeekSlider");
            slider.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(first.position, 40, "the focused slider handles the arrow once");
            compare(first.toggles, 1);
        }
        function test_touch_seek_keeps_island_open_and_close_cancels_edit() {
            Mpris.players.values = [first];
            theme.islandAutoCollapseSeconds = 1;
            island.expand();
            wait(20);
            mouseMove(root, 620, 780);
            const slider = findChild(island, "mediaSeekSlider");
            const seek = findChild(island, "islandMediaSeek");
            const touch = touchEvent(slider);
            touch.press(0, slider, slider.width * 0.2, slider.height / 2).commit();
            touch.move(0, slider, slider.width * 0.7, slider.height / 2).commit();
            tryCompare(seek, "editing", true);
            wait(1150);
            compare(island.expanded, true, "a held touch seek cannot be collapsed by inactivity");
            compare(first.position, 30, "preview stays local until release");
            island.collapse();
            touch.release(0, slider, slider.width * 0.7, slider.height / 2).commit();
            compare(first.position, 30, "closing during a gesture cancels the pending seek");
            compare(seek.editing, false);
        }
        function test_activity_priority_and_feedback_keep_expanded_controls() {
            openTimer();
            Mpris.players.values = [first];
            compare(island.activityCount, 2);
            compare(island.primaryKind, "timer");
            island.notice = "충전 중 · 50%";
            compare(island.primaryKind, "notice");
            island.level = 65;
            compare(island.primaryKind, "volume");
            compare(island.expanded, true, "hardware feedback does not close the controls");
            countdown.running = false;
            countdown.finished = true;
            compare(island.primaryKind, "finished");
            theme.islandShowTimer = false;
            compare(island.primaryKind, "volume");
            theme.islandShowVolume = false;
            compare(island.primaryKind, "notice");
            theme.islandShowNotices = false;
            compare(island.primaryKind, "media");
            theme.islandEnabled = false;
            compare(island.active, false);
            compare(island.expanded, false);
        }
        function test_notice_offers_one_tap_action_folded_and_open() {
            island.notice = "스크린샷을 저장했습니다 · marshmallow-20261203-101500-full.png";
            wait(20);
            compare(findChild(island, "islandNoticeActionCompact").visible, false, "plain notices have no action");
            const plainWidth = island.targetWidth;
            island.noticeAction = "열기";
            island.noticeActionName = "저장한 스크린샷 열기";
            wait(20);
            const folded = findChild(island, "islandNoticeActionCompact");
            compare(folded.visible, true);
            compare(folded.Accessible.name, "저장한 스크린샷 열기");
            verify(island.targetWidth >= plainWidth, "room is kept for the action");
            const inside = folded.mapToItem(island.body, 0, 0);
            verify(inside.x >= 0 && inside.x + folded.width <= island.body.width + 0.5, "the action sits inside the pill");
            island.compactHeight = 32;
            island.finishMotion();
            verify(folded.height >= 48 && folded.width >= 48);
            compare(island.body.height, 32);
            mouseClick(folded, folded.width / 2, 46);
            island.compactHeight = 48;
            compare(noticeActions.count, 1, "one tap runs the action");
            compare(island.expanded, false, "the action does not just open the island");
            // Opened, the notice shows a full-size action under its text.
            mouseClick(findChild(island, "islandExpand"), 10, 10);
            tryCompare(island, "expanded", true);
            compare(findChild(island, "islandNoticeActionCompact").visible, false);
            const open = findChild(island, "islandNoticeAction");
            compare(open.visible, true);
            verify(open.width >= 48 && open.height >= 48);
            // expanded changes before scheduleMorph's queued geometry update.
            // The renderer may already be idle; wait for the actual geometry
            // rather than requiring an additional rendered frame.
            tryCompare(island, "morphPending", false);
            tryCompare(island.body, "height", island.targetHeight);
            const scroll = findChild(island, "islandScroll");
            tryVerify(function() {
                const position = open.mapToItem(scroll, 0, 0);
                return position.y >= 0 && position.y + open.height <= scroll.height + 0.5;
            }, 2000, "the whole action is inside the scroll viewport");
            mouseClick(open);
            compare(noticeActions.count, 2);
            // Hidden notices never offer an action.
            island.collapse();
            theme.islandShowNotices = false;
            wait(20);
            compare(island.hasNoticeAction, false);
            compare(findChild(island, "islandNoticeActionCompact").visible, false);
        }
        function test_notice_action_replacement_is_not_a_held_click_data() {
            return [{tag:"compact", expanded:false}, {tag:"expanded", expanded:true}];
        }
        function test_notice_action_replacement_is_not_a_held_click(data) {
            island.notice = "완료";
            island.noticeAction = "열기";
            island.noticeActionName = "저장한 파일 열기";
            const first = {id:1};
            const second = {id:2};
            island.noticeActionToken = first;
            if (data.expanded) island.expand();
            tryCompare(island, "expanded", data.expanded);
            tryCompare(island, "morphPending", false);
            tryCompare(island.body, "height", island.targetHeight);
            const button = findChild(island, data.expanded ? "islandNoticeAction" : "islandNoticeActionCompact");
            tryCompare(button, "visible", true);
            if (data.expanded) {
                button.forceActiveFocus(Qt.TabFocusReason);
                const scroll = findChild(island, "islandScroll");
                tryVerify(function() {
                    const p = button.mapToItem(scroll, 0, 0);
                    return p.y >= 0 && p.y + button.height <= scroll.height + 0.5;
                });
            }
            mousePress(button);
            verify(button.holdingNotice);
            island.noticeActionToken = second; // same visible label and text
            verify(button.invalidated);
            mouseRelease(button);
            compare(noticeActions.count, 0);
            mousePress(button);
            island.noticeActionToken = first;
            island.noticeActionToken = second;
            verify(button.invalidated);
            mouseRelease(button);
            compare(noticeActions.count, 0, "restoring the token cannot restore a held action");
            mouseClick(button);
            compare(noticeActions.count, 1, "a new press can choose the current action");
        }
        function test_narrow_long_notice_and_reduced_motion() {
            island.availableWidth = 260;
            island.notice = "아주 긴 상태 안내입니다. ".repeat(20);
            verify(island.targetWidth <= 260);
            theme.motionEnabled = true;
            island.expand();
            wait(20);
            compare(island.moving, false);
            compare(island.body.width, island.targetWidth);
            compare(island.targetWidth, 260);
            compare(island.body.height, island.targetHeight);
            verify(findChild(island, "islandCollapse").width >= 48);
            compare(island.clock(3661), "1:01:01");
            compare(island.clock(NaN), "00:00");
        }
        function test_pinning_collapse_escape_and_timeout() {
            theme.islandAutoCollapseSeconds = 1;
            openTimer();
            mouseClick(findChild(island, "islandPin"));
            compare(island.pinned, true);
            mouseMove(root, 620, 780);
            wait(1150);
            compare(island.expanded, true);
            island.forceActiveFocus();
            keyClick(Qt.Key_Escape);
            compare(island.expanded, false);
            compare(island.pinned, false);
            island.expand();
            mouseMove(root, 620, 780);
            tryCompare(island, "expanded", false, 1600);
            theme.islandAutoCollapseSeconds = 0;
            island.expand();
            wait(1150);
            compare(island.expanded, true, "zero disables automatic collapse");
        }
        function test_short_landscape_scroll_reaches_all_controls() {
            island.availableHeight = 360;
            countdown.running = true;
            Mpris.players.values = [first, second];
            island.notice = "충전 중입니다. 타이머와 음악을 함께 조작할 수 있습니다.";
            island.level = 65;
            island.expand();
            wait(30);
            compare(island.targetHeight, 360);
            const scroll = findChild(island, "islandScroll");
            const collapse = findChild(island, "islandCollapse");
            const headerTop = collapse.mapToItem(island, 0, 0).y;
            verify(scroll.contentHeight > scroll.height);
            const touch = touchEvent(scroll);
            touch.press(0, scroll, scroll.width / 2, scroll.height - 12).commit();
            for (let step = 1; step <= 5; step++) {
                touch.move(0, scroll, scroll.width / 2, scroll.height - 12 - step * 40).commit();
                wait(20);
            }
            touch.release(0, scroll, scroll.width / 2, scroll.height - 12 - 5 * 40).commit();
            tryVerify(() => scroll.contentY > 0, 1000, "touch drag scrolls the activity list");
            tryCompare(scroll, "moving", false, 3000, "touch flick settles before the wheel gesture");
            mouseWheel(scroll, scroll.width / 2, scroll.height / 2, 0, -720);
            verify(waitForRendering(scroll), "wheel gesture reaches a rendered frame");
            // A button can already be visible while the list is still coasting.
            // Flickable consumes the first click during motion to stop the list.
            tryCompare(scroll, "moving", false, 3000, "wheel scrolling settles before clicking the media button");
            const toggle = findChild(island, "islandMediaToggle");
            tryVerify(() => {
                const point = toggle.mapToItem(scroll, 0, 0);
                return point.y >= 0 && point.y + toggle.height <= scroll.height + 1;
            }, 1000, "bottom media controls remain reachable");
            compare(collapse.mapToItem(island, 0, 0).y, headerTop, "close stays above the scrolling content");
            mouseClick(toggle);
            compare(first.toggles, 1);
            const cancel = findChild(island, "islandTimerCancel");
            cancel.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const cancelPoint = cancel.mapToItem(scroll, 0, 0);
            verify(cancelPoint.y >= 0 && cancelPoint.y + cancel.height <= scroll.height + 1,
                "keyboard focus scrolls the timer action into view");
            keyClick(Qt.Key_Space);
            compare(island.hasTimer, false);
            compare(island.hasMedia, true);
            mouseClick(collapse);
            compare(island.expanded, false);
        }
        // C19: the fading pill keeps what it showed instead of an older notice.
        function test_ended_level_fades_out_unchanged() {
            island.notice = "배터리 사용 · 80%";
            island.notice = "";
            island.level = 50;
            compare(island.compactLabel, "50%");
            const width = island.targetWidth;
            island.level = -1;
            compare(island.active, false);
            compare(island.compactLabel, "50%", "no stale notice text while fading");
            compare(island.compactSymbol, "speaker");
            compare(island.targetWidth, width, "no width change while fading");
            compare(island.displayLevel, 50, "the level bar does not drain");
            island.notice = "새 알림";
            compare(island.compactLabel, "새 알림");
            island.notice = "";
            wait(350);
        }
        // C13: a touch-synthesized hover must not keep the island open.
        function test_only_a_real_pointer_pauses_auto_collapse() {
            const hover = findChild(island, "islandHover");
            verify(hover !== null);
            compare(hover.acceptedDevices & PointerDevice.TouchScreen, 0);
            verify(hover.acceptedDevices & PointerDevice.Mouse);
        }
            function test_clicking_outside_folds_an_open_island() {
            openTimer();
            island.windowActivityChanged(true);
            island.windowActivityChanged(false);
            compare(island.expanded, false, "losing the keyboard to another window folds it");
            compare(island.active, true, "the activity itself stays");
            openTimer();
            mouseClick(findChild(island, "islandPin"));
            compare(island.pinned, true);
            island.windowActivityChanged(true);
            island.windowActivityChanged(false);
            compare(island.expanded, true, "a pinned island stays open");
            island.collapse();
            // Opened without ever holding the keyboard: the timer and Esc still fold it.
            island.expand();
            island.heldKeyboard = false;
            island.windowActivityChanged(false);
            compare(island.expanded, true);
            island.collapse();
            countdown.cancel();
        }
        function test_paused_music_steps_aside_and_returns_when_it_plays() {
            const title = first.trackTitle;
            island.pausedHideMs = 80;
            Mpris.players.values = [first];
            tryCompare(island, "primaryKind", "media");
            wait(200);
            compare(island.active, true, "playing music never steps aside");
            first.playbackState = MprisPlaybackState.Paused;
            compare(media.paused, true);
            tryCompare(island, "active", false, 2000, "paused music alone leaves after the wait");
            compare(island.pausedRested, true);
            compare(media.present, true, "the player itself is kept");
            first.playbackState = MprisPlaybackState.Playing;
            tryCompare(island, "active", true, 2000, "playing again brings the pill back");
            compare(island.pausedRested, false);
            wait(200);
            compare(island.active, true, "playing music never steps aside");
            // Opened before the wait ends: it stays, and the wait starts over once folded.
            island.pausedHideMs = 250;
            first.playbackState = MprisPlaybackState.Paused;
            tryCompare(media, "playing", false);
            island.expand();
            tryCompare(island, "expanded", true);
            wait(350);
            compare(island.active, true, "an open island is never hidden under the user");
            island.collapse();
            wait(120);
            compare(island.active, true, "folding starts the full wait again");
            tryCompare(island, "active", false, 2000);
            // Another track is news: the pill shows again and waits once more.
            first.trackTitle = "다음 곡";
            tryCompare(island, "active", true, 2000);
            compare(island.compactLabel, "일시 정지 · 다음 곡");
            // Another activity in front keeps paused music waiting quietly behind it.
            countdown.running = true;
            wait(350);
            compare(island.pausedRested, false);
            countdown.cancel();
            tryCompare(island, "active", false, 2000);
            first.trackTitle = title;
            first.playbackState = MprisPlaybackState.Playing;
            tryCompare(island, "active", true, 2000);
            island.pausedHideMs = 120000;
        }
        function test_middle_click_plays_and_pauses_the_folded_music_pill() {
            Mpris.players.values = [first];
            tryCompare(island, "primaryKind", "media");
            const pill = findChild(island, "islandExpand");
            mouseClick(pill, pill.width / 2, pill.height / 2, Qt.MiddleButton);
            compare(first.toggles, 1);
            compare(media.playing, false);
            compare(island.expanded, false, "a middle click does not open the island");
            mouseClick(pill, pill.width / 2, pill.height / 2, Qt.MiddleButton);
            compare(first.toggles, 2);
            compare(media.playing, true);
            // Another activity in front: the middle click leaves the music alone.
            countdown.running = true;
            compare(island.primaryKind, "timer");
            mouseClick(pill, pill.width / 2, pill.height / 2, Qt.MiddleButton);
            compare(first.toggles, 2);
            countdown.cancel();
            mouseClick(pill, pill.width / 2, pill.height / 2);
            tryCompare(island, "expanded", true);
            island.collapse();
        }
    }
}
