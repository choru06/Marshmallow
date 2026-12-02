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
        property bool isDark: false
        property bool motionEnabled: false
        property bool fades: false
        property real travel: 0
        property string fontFamily: "sans"
        property bool islandEnabled: true
        property bool islandShowTimer: true
        property bool islandShowMedia: true
        property bool islandShowVolume: true
        property bool islandShowNotices: true
        property int islandWidth: 360
        property int islandAutoCollapseSeconds: 6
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
        property int remaining: 300
        property real progress: 0.5
        function add(minutes) { remaining += minutes * 60; }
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
        property int playbackState: MprisPlaybackState.Playing
        readonly property bool isPlaying: playbackState === MprisPlaybackState.Playing
        property bool canTogglePlaying: true
        property bool canGoNext: true
        property bool canGoPrevious: true
        property bool positionSupported: true
        property bool lengthSupported: true
        property real length: 240
        property real position: 30
        property int toggles: 0
        property int nextCalls: 0
        property int previousCalls: 0
        function togglePlaying() { toggles += 1; playbackState = isPlaying ? MprisPlaybackState.Paused : MprisPlaybackState.Playing; }
        function next() { nextCalls += 1; }
        function previous() { previousCalls += 1; }
    }
    Player { id: first; dbusName: "org.mpris.MediaPlayer2.first" }
    Player { id: second; dbusName: "org.mpris.MediaPlayer2.second"; identity: "다른 재생기" }
    Shell.MediaState { id: media }
    Shell.Island { id: island; theme: theme; timer: countdown; media: media; x: 16; y: 16 }

    TestCase {
        name: "DynamicIsland"
        when: windowShown
        function init() {
            theme.islandEnabled = true;
            theme.islandShowTimer = true;
            theme.islandShowMedia = true;
            theme.islandShowVolume = true;
            theme.islandShowNotices = true;
            theme.islandAutoCollapseSeconds = 6;
            theme.motionEnabled = false;
            countdown.cancel();
            countdown.remaining = 300;
            Mpris.players.values = [];
            media.preferredPlayer = "";
            media.trackProgress = false;
            first.playbackState = MprisPlaybackState.Playing;
            second.playbackState = MprisPlaybackState.Playing;
            first.canTogglePlaying = true;
            first.canGoPrevious = true;
            first.canGoNext = true;
            first.toggles = 0;
            first.nextCalls = 0;
            first.previousCalls = 0;
            island.notice = "";
            island.level = -1;
            island.availableWidth = 480;
            island.availableHeight = 640;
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
        function test_timer_pause_add_resume_and_cancel() {
            openTimer();
            const pause = findChild(island, "islandTimerPause");
            const add = findChild(island, "islandAddMinute");
            const cancel = findChild(island, "islandTimerCancel");
            for (const button of [pause, add, cancel]) verify(button.width >= 48 && button.height >= 48);
            mouseClick(pause);
            compare(countdown.paused, true);
            compare(island.hasTimer, true, "paused timers remain available");
            mouseClick(add);
            compare(countdown.remaining, 360);
            mouseClick(pause);
            compare(countdown.running, true);
            mouseClick(cancel);
            compare(island.active, false);
            compare(island.expanded, false);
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
        function test_media_capabilities_disable_unavailable_actions() {
            first.canGoPrevious = false;
            first.canGoNext = false;
            first.canTogglePlaying = false;
            Mpris.players.values = [first];
            island.expand();
            wait(20);
            for (const name of ["islandMediaPrevious", "islandMediaToggle", "islandMediaNext"])
                compare(findChild(island, name).enabled, false);
            media.previous(); media.next(); media.toggle();
            compare(first.previousCalls, 0); compare(first.nextCalls, 0); compare(first.toggles, 0);
            first.playbackState = MprisPlaybackState.Stopped;
            compare(island.hasMedia, false);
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
    }
}
