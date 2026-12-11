// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Services.Mpris
import "shell" as Shell

Item {
    id: root
    width: 720
    height: 800
    QtObject {
        id: theme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property bool isDark: false
        property bool highContrast: false
        property bool reduceTransparency: false
        property string graphicsQuality: "balanced"
        property int glossStrength: 60
        property bool motionEnabled: false
        property bool reducedMotion: false
        property bool fades: false
        property real motionStrength: 1
        property real travel: 0
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        property string mediaArtworkMode: "local"
        property int mediaSeekStep: 10
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? ms : 0; }
    }
    component Player: QtObject {
        property string dbusName: ""
        property string identity: "테스트 재생기"
        property string trackTitle: "아주 긴 한글 곡 제목으로 작은 화면에서도 제목과 버튼을 확인합니다"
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
        property bool canControl: true
        property bool shuffleSupported: false
        property bool shuffle: false
        property bool loopSupported: false
        property int loopState: MprisLoopState.None
        property bool positionSupported: true
        property bool lengthSupported: true
        property real length: 240
        property real position: 30
        property int positionWrites: 0
        onPositionChanged: positionWrites += 1
        property int seekCalls: 0
        property real lastOffset: 0
        property int raiseCalls: 0
        property int toggles: 0
        function togglePlaying() { toggles += 1; playbackState = isPlaying ? MprisPlaybackState.Paused : MprisPlaybackState.Playing; }
        property int nextCalls: 0
        property int previousCalls: 0
        function next() { nextCalls += 1; }
        function previous() { previousCalls += 1; }
        function seek(seconds) { seekCalls += 1; lastOffset = seconds; }
        function raise() { raiseCalls += 1; }
    }
    Player { id: first; dbusName: "org.mpris.MediaPlayer2.first" }
    Player { id: second; dbusName: "org.mpris.MediaPlayer2.second"; identity: "다른 재생기" }
    Player { id: third; dbusName: "org.mpris.MediaPlayer2.third"; identity: "세 번째 재생기" }
    Player { id: replacement; dbusName: "org.mpris.MediaPlayer2.second"; identity: "새 재생기" }
    Shell.MediaState { id: media }
    Shell.MediaSeekBar { id: progress; theme: theme; media: media; x: 20; y: 20; width: 320 }
    Shell.MediaArtwork { id: artwork; theme: theme; x: 380; y: 20; active: false }
    Shell.MediaCard { id: card; theme: theme; media: media; x: 20; y: 120; width: 360 }
    Component {
        id: presentedMediaFactory
        Window {
            id: mediaWindow
            required property var theme
            required property var media
            width: 360
            height: 180
            visibility: Window.Windowed
            Shell.MediaSeekBar {
                objectName: "hostedMediaSeek"
                theme: mediaWindow.theme
                media: mediaWindow.media
                width: 320
            }
            Shell.MediaArtwork {
                objectName: "hostedMediaArtwork"
                theme: mediaWindow.theme
                y: 100
                artworkUrl: Qt.resolvedUrl("shell/icons/play.svg").toString()
                active: true
            }
        }
    }

    TestCase {
        name: "MediaControls"
        when: windowShown
        function init() {
            failOnWarning(/.*/);
            theme.motionEnabled = false;
            theme.reducedMotion = false;
            theme.highContrast = false;
            theme.reduceTransparency = false;
            theme.graphicsQuality = "balanced";
            theme.glossStrength = 60;
            theme.fades = false;
            theme.travel = 0;
            card.pickerOpen = false;
            card.visible = true;
            card.enabled = true;
            Mpris.players.values = [];
            media.preferredInstance = null;
            media.recentInstance = null;
            media.playingAtChoice = [];
            media.lastShown = "";
            media.trackProgress = false;
            for (const player of [first, second, third, replacement]) {
                player.playbackState = MprisPlaybackState.Playing;
                player.uniqueId = 1;
                player.canSeek = true;
                player.canRaise = true;
                player.canControl = true;
                player.shuffleSupported = false;
                player.shuffle = false;
                player.loopSupported = false;
                player.loopState = MprisLoopState.None;
                player.canTogglePlaying = true;
                player.canGoNext = true;
                player.canGoPrevious = true;
                player.positionSupported = true;
                player.lengthSupported = true;
                player.length = 240;
                player.position = 30;
                player.positionWrites = 0;
                player.seekCalls = 0;
                player.raiseCalls = 0;
                player.toggles = 0;
                player.nextCalls = 0;
                player.previousCalls = 0;
                player.trackArtUrl = "";
            }
            Mpris.players.values = [first];
            theme.mediaSeekStep = 10;
            theme.mediaArtworkMode = "local";
            artwork.artworkUrl = "";
            artwork.active = false;
            artwork.visible = true;
            artwork.width = 64;
            artwork.height = 64;
            artwork.radius = 14;
            card.media = media;
            card.width = 360;
            progress.enabled = true;
            progress.visible = true;
            progress.width = 320;
            root.forceActiveFocus(Qt.OtherFocusReason);
            mouseMove(root, 700, 780);
            wait(20);
        }
        // C27: every output shares one MediaState; each asks for the progress
        // clock on its own, and a card given a MediaState builds no other one.
        function test_queue_controls_capabilities_keyboard_and_reflow() {
            const shuffle = findChild(card, "mediaCardShuffle");
            const repeat = findChild(card, "mediaCardRepeat");
            verify(!shuffle.visible);
            verify(!repeat.visible);
            first.shuffleSupported = true;
            first.loopSupported = true;
            card.width = 300;
            tryVerify(() => shuffle.visible && repeat.visible);
            verify(shuffle.width >= 48 && shuffle.height >= 48);
            verify(repeat.width >= 48 && repeat.height >= 48);
            // The narrow card stacks the two buttons on its next layout pass.
            tryVerify(() => repeat.mapToItem(card, 0, 0).y > shuffle.mapToItem(card, 0, 0).y);
            shuffle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(first.shuffle, true);
            compare(shuffle.text, "셔플 켜짐");
            repeat.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(first.loopState, MprisLoopState.Playlist);
            keyClick(Qt.Key_Space);
            compare(first.loopState, MprisLoopState.Track);
            keyClick(Qt.Key_Space);
            compare(first.loopState, MprisLoopState.None);
            verify(!media.pinned);
            first.canControl = false;
            tryVerify(() => !shuffle.visible && !repeat.visible);
        }
        function test_queue_gesture_does_not_change_replacement_player() {
            first.shuffleSupported = true;
            second.shuffleSupported = true;
            first.loopSupported = true;
            second.loopSupported = true;
            Mpris.players.values = [first, second];
            verify(media.selectPlayer(first.dbusName));
            const shuffle = findChild(card, "mediaCardShuffle");
            tryVerify(() => shuffle.visible);
            mousePress(shuffle);
            const revision = media.playerRevision;
            verify(media.selectPlayer(second.dbusName));
            mouseRelease(shuffle);
            compare(second.shuffle, false);
            compare(first.shuffle, false);
            verify(!media.changeLoop(revision, "none"));
            compare(second.loopState, MprisLoopState.None);
            // Switching players relays the card out; click where the button now is.
            waitForRendering(card);
            mouseClick(shuffle);
            compare(second.shuffle, true);
            // Even a change that returns to the original state invalidates
            // a held gesture, rather than acting on a stale observation.
            mousePress(shuffle);
            second.shuffle = false;
            second.shuffle = true;
            mouseRelease(shuffle);
            compare(second.shuffle, true);
            verify(media.pinned);
        }
        function test_transport_buttons_keep_the_pressed_track_and_player() {
            Mpris.players.values = [first, second];
            verify(media.selectPlayer(first.dbusName));
            waitForRendering(card);
            const forward = findChild(card, "mediaCardSeekForward");
            const toggle = findChild(card, "mediaCardToggle");
            const guard = findChild(forward, "mediaActionGuard");
            verify(guard !== null);
            compare(guard.transportCommand, "seekBy");
            compare(forward.action, null, "the native Qt Button.action remains untouched");
            mousePress(forward);
            verify(guard.held, "the actual button press was captured");
            first.uniqueId += 1;
            verify(guard.invalidated);
            mouseRelease(forward);
            compare(first.position, 30, "the new track must not be sought");
            mousePress(toggle);
            verify(media.selectPlayer(second.dbusName));
            wait(0);
            verify(media.selectPlayer(first.dbusName));
            wait(0);
            mouseRelease(toggle);
            compare(first.toggles, 0, "switching away and back invalidates the press");
            compare(second.toggles, 0);
            mousePress(toggle);
            first.playbackState = MprisPlaybackState.Paused;
            mouseRelease(toggle);
            compare(first.toggles, 0, "external pause is not reversed by an old press");
            waitForRendering(card);
            mouseClick(forward);
            compare(first.position, 40, "a new gesture uses the current track");
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(first.toggles, 1, "keyboard activation still works");
        }
        function test_transport_rechecks_player_after_remembering() {
            Mpris.players.values = [first, second];
            for (const command of ["toggle","next","previous","seekTo","seekBy"]) {
                media.releasePlayer();
                media.recentInstance = null;
                Mpris.players.values = [first];
                Mpris.players.values = [first, second];
                compare(media.player,first);
                const swap = () => {
                    if (media.recentInstance === first) media.selectPlayerInstance(second);
                };
                media.recentInstanceChanged.connect(swap);
                try {
                    if (command === "seekTo" || command === "seekBy")
                        verify(!media[command](10,media.trackKey));
                    else verify(!media[command]());
                    compare(media.player,second);
                    compare(first.toggles+second.toggles+first.nextCalls+second.nextCalls+
                            first.previousCalls+second.previousCalls,0);
                    compare(first.position,30);
                    compare(second.position,30);
                } finally { media.recentInstanceChanged.disconnect(swap); }
            }
        }
        function test_transport_rechecks_track_and_capability_after_remembering() {
            const change = () => {
                if (media.recentInstance === first) first.uniqueId++;
            };
            media.recentInstanceChanged.connect(change);
            try {
                verify(!media.seekTo(20,media.trackKey));
                compare(first.position,30);
                media.recentInstance = null;
                verify(!media.next());
                compare(first.nextCalls,0);
            } finally { media.recentInstanceChanged.disconnect(change); }
            media.recentInstance = null;
            const pause = () => {
                if (media.recentInstance === first) first.playbackState = MprisPlaybackState.Paused;
            };
            media.recentInstanceChanged.connect(pause);
            try {
                verify(!media.toggle());
                compare(first.toggles,0);
            } finally { media.recentInstanceChanged.disconnect(pause); }
            verify(media.toggle());
            compare(first.toggles,1);
        }
        function test_seek_rechecks_duration_after_remembering() {
            for (const command of ["seekTo", "seekBy"]) {
                for (const restored of [false, true]) {
                    media.recentInstance = null;
                    first.length = 240;
                    first.position = 30;
                    first.positionWrites = 0;
                    const change = () => {
                        if (media.recentInstance !== first) return;
                        first.length = 120;
                        if (restored) first.length = 240;
                    };
                    media.recentInstanceChanged.connect(change);
                    try {
                        verify(!media[command](200, media.trackKey));
                        compare(first.position, 30);
                        compare(first.positionWrites, 0);
                        compare(first.seekCalls, 0);
                    } finally { media.recentInstanceChanged.disconnect(change); }
                }
            }
            verify(media.seekTo(100, media.trackKey));
            compare(first.position, 100);
        }
        function test_player_management_buttons_do_not_redirect_a_held_press() {
            Mpris.players.values = [first, second, third];
            verify(media.selectPlayer(first.dbusName));
            waitForRendering(card);
            const swap = findChild(card, "mediaCardPlayerNext");
            const open = findChild(card, "mediaCardPlayerOpen");
            const pin = findChild(card, "mediaCardSelectionMode");
            mousePress(swap);
            Mpris.players.values = [first, replacement, third];
            mouseRelease(swap);
            compare(media.player, first);
            mousePress(open);
            verify(media.selectPlayer(third.dbusName));
            mouseRelease(open);
            compare(first.raiseCalls, 0);
            compare(third.raiseCalls, 0);
            waitForRendering(card);
            mouseClick(open);
            compare(third.raiseCalls, 1);
            mousePress(pin);
            media.releasePlayer();
            mouseRelease(pin);
            verify(!media.pinned);
            pin.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            verify(media.pinned);
        }
        function test_shared_media_state_watchers_and_no_private_copy() {
            compare(findChild(card, "ownMediaState").active, false, "the host's MediaState is used");
            const a = {}, b = {};
            compare(media.progressClock.running, false);
            media.watchProgress(a, true);
            media.watchProgress(b, true);
            media.watchProgress(b, true);
            compare(media.progressWatchers.length, 2);
            compare(media.progressClock.running, true);
            media.watchProgress(a, false);
            compare(media.progressClock.running, true, "another output still shows the progress");
            media.watchProgress(b, false);
            compare(media.progressClock.running, false);
            card.media = null;
            compare(findChild(card, "ownMediaState").active, true);
            card.media = media;
        }
        function test_opening_progress_refreshes_before_the_first_interval() {
            const watcher = {};
            first.positionWrites = 0;
            compare(media.progressClock.running, false);
            media.watchProgress(watcher, true);
            tryVerify(() => first.positionWrites > 0, 500);
            media.watchProgress(watcher, false);
            compare(media.progressClock.running, false);
        }
        function test_relative_seek_reads_live_position() {
            // A JavaScript getter models Quickshell's interpolated C++ getter:
            // reading returns the live position, but no notify signal is emitted.
            let actual = 30;
            let relative = 0;
            const player = {
                dbusName: "org.mpris.MediaPlayer2.interpolated",
                identity: "Interpolated",
                trackTitle: "Track",
                trackArtist: "",
                trackAlbum: "",
                trackArtUrl: "",
                uniqueId: 1,
                isPlaying: true,
                playbackState: MprisPlaybackState.Playing,
                canTogglePlaying: false,
                canGoNext: false,
                canGoPrevious: false,
                canSeek: true,
                canRaise: false,
                positionSupported: true,
                lengthSupported: true,
                length: 240,
                get position() { return actual; },
                set position(value) { actual = value; },
                seek(offset) { relative = offset; },
                positionChanged() {}
            };
            Mpris.players.values = [player];
            compare(media.position, 30);
            actual = 90;
            compare(media.position, 30);
            verify(media.seekBy(10, media.trackKey));
            compare(actual, 100);
            actual = 120;
            verify(media.seekBy(-10, media.trackKey));
            compare(actual, 110);
            actual = 300;
            verify(media.seekBy(-10, media.trackKey));
            compare(actual, 230);
            actual = NaN;
            verify(media.seekBy(10, media.trackKey));
            compare(relative, 10);
            Mpris.players.values = [first];
        }
        function sliderX(fraction) {
            const slider = progress.slider;
            return slider.leftPadding + slider.handle.width / 2
                + fraction * (slider.availableWidth - slider.handle.width);
        }
        function test_metadata_selection_and_player_launch() {
            compare(media.album, first.trackAlbum);
            compare(media.artworkUrl, "");
            first.trackArtUrl = "https://example.test/cover.png";
            compare(media.artworkUrl, first.trackArtUrl);
            // The default local policy must not request this synthetic URL.
            first.trackArtUrl = "";
            const before = media.trackKey;
            first.uniqueId += 1;
            verify(media.trackKey !== before);
            verify(media.raisePlayer());
            compare(first.raiseCalls, 1);
            first.canRaise = false;
            verify(!media.raisePlayer());
            compare(first.raiseCalls, 1);
            first.playbackState = MprisPlaybackState.Paused;
            verify(media.selectPlayerInstance(first));
            Mpris.players.values = [first, second];
            compare(media.player, first);
            verify(media.paused);
            const pausedTrack = media.trackKey;
            media.cyclePlayer();
            compare(media.player, second);
            verify(media.trackKey !== pausedTrack);
        }
        function test_seek_guardrails_and_live_stream_fallback() {
            const key = media.trackKey;
            verify(media.seekTo(999, key));
            compare(first.position, 240);
            verify(media.seekBy(-999, key));
            compare(first.position, 0);
            verify(!media.seekTo(NaN, key));
            verify(!media.seekBy(Infinity, key));
            verify(!media.seekTo(100, "stale-track"));
            compare(first.position, 0);
            first.canSeek = false;
            verify(!media.seekTo(100, key));
            verify(!media.seekBy(10, key));
            compare(progress.slider.enabled, false);
            first.canSeek = true;
            first.positionSupported = false;
            verify(!media.canSetPosition);
            verify(!media.seekTo(100, key));
            verify(media.seekBy(15, key));
            compare(first.seekCalls, 1);
            compare(first.lastOffset, 15);
            first.positionSupported = true;
            first.lengthSupported = false;
            compare(media.duration, 0);
            verify(media.seekBy(-10, key));
            compare(first.seekCalls, 2);
            compare(first.lastOffset, -10);
            Mpris.players.values = [];
            verify(!media.seekBy(10));
            verify(!media.seekTo(10));
            verify(!media.raisePlayer());
        }
        function test_seek_rail_aligns_with_thumb_and_observed_marker_follows_preview() {
            const slider = progress.slider;
            const rail = findChild(progress, "mediaSeekRail");
            const fill = findChild(progress, "mediaSeekFill");
            const mark = findChild(progress, "mediaSeekObservedMark");
            verify(rail && fill && mark);
            first.position = 0;
            tryCompare(slider, "value", 0);
            compare(fill.width, 0);
            fuzzyCompare(rail.x, slider.handle.x + slider.handle.width / 2, 0.001);
            first.position = 240;
            tryCompare(slider, "value", 240);
            fuzzyCompare(rail.x + fill.width, slider.handle.x + slider.handle.width / 2, 0.001);
            first.position = 30;
            first.positionWrites = 0;
            tryCompare(slider, "value", 30);
            verify(!mark.visible);
            mousePress(slider, sliderX(0.125), slider.height / 2);
            mouseMove(slider, sliderX(0.75), slider.height / 2);
            tryVerify(() => mark.visible);
            fuzzyCompare(rail.x + fill.x + fill.width, slider.handle.x + slider.handle.width / 2, 0.01);
            fuzzyCompare(rail.x + mark.x + mark.width / 2, sliderX(0.125), 1);
            verify(slider.Accessible.description.includes("이동 미리보기"));
            compare(first.positionWrites, 0);
            progress.cancelEdit();
            tryCompare(mark, "visible", false);
            mouseRelease(slider, sliderX(0.75), slider.height / 2);
            compare(first.positionWrites, 0);
            compare(first.position, 30);
        }
        function test_sugar_ribbon_tracks_both_directions_and_cancels() {
            const slider = progress.slider;
            const ribbon = findChild(progress, "mediaSeekPreviewRibbon");
            const mark = findChild(progress, "mediaSeekObservedMark");
            verify(ribbon && mark);
            first.position = 120;
            tryCompare(slider, "value", 120);
            first.positionWrites = 0;
            verify(!ribbon.visible);
            mousePress(slider, sliderX(0.5), slider.height / 2);
            mouseMove(slider, sliderX(0.8), slider.height / 2);
            tryVerify(() => ribbon.visible && mark.visible);
            fuzzyCompare(ribbon.x, sliderX(0.5), 1);
            fuzzyCompare(ribbon.x + ribbon.width, sliderX(0.8), 1);
            mouseMove(slider, sliderX(0.2), slider.height / 2);
            tryVerify(() => ribbon.visible && mark.visible);
            fuzzyCompare(ribbon.x, sliderX(0.2), 1);
            fuzzyCompare(ribbon.x + ribbon.width, sliderX(0.5), 1);
            theme.highContrast = true;
            compare(ribbon.border.width, 2);
            compare(ribbon.color.a, 0);
            theme.highContrast = false;
            theme.reduceTransparency = true;
            compare(ribbon.color.a, 0);
            theme.reduceTransparency = false;
            theme.graphicsQuality = "simple";
            compare(ribbon.color.a, 0);
            compare(ribbon.height, 8);
            progress.cancelEdit();
            tryCompare(ribbon, "visible", false);
            mouseRelease(slider, sliderX(0.2), slider.height / 2);
            compare(first.positionWrites, 0);
            compare(first.position, 120);
        }
        function test_mouse_seek_previews_then_commits_once() {
            const slider = progress.slider;
            verify(slider.height >= 48);
            mousePress(slider, sliderX(0.125), slider.height / 2);
            mouseMove(slider, sliderX(0.5), slider.height / 2);
            mouseMove(slider, sliderX(0.75), slider.height / 2);
            compare(first.positionWrites, 0, "dragging does not flood the player with seek requests");
            fuzzyCompare(progress.previewPosition, 180, 1);
            // Position refreshes during playback must not move the user's preview.
            first.position = 31;
            first.positionWrites = 0;
            fuzzyCompare(progress.previewPosition, 180, 1);
            mouseRelease(slider, sliderX(0.75), slider.height / 2);
            compare(first.positionWrites, 1);
            fuzzyCompare(first.position, 180, 1);
            compare(progress.editing, false);
            first.position = 190;
            tryCompare(slider, "value", 190);
        }
        function test_track_and_duration_changes_never_glide_between_coordinate_planes() {
            const slider=progress.slider;
            theme.travel=12;
            theme.motionEnabled=true;
            first.position=180;
            tryVerify(()=>progress.paintedPosition>0.125 && progress.paintedPosition<0.75);
            first.uniqueId+=1;
            first.length=300;
            first.position=15;
            fuzzyCompare(progress.paintedPosition,0.05,0.001);
            tryCompare(progress,"coordinatePending",false);
            fuzzyCompare(progress.paintedPosition,0.05,0.001);
            first.length=60;
            fuzzyCompare(progress.paintedPosition,0.25,0.001);
            tryCompare(progress,"coordinatePending",false);
            first.position=30;
            verify(progress.paintedPosition<0.5,"a same-plane external seek still glides");
            tryCompare(progress,"paintedPosition",0.5);
            first.positionWrites=0;
            first.uniqueId+=1;
            first.position=3;
            // A new press need not wait for the coalescer to acquire ownership.
            // Use an exact 10-second step: Qt's click path quantizes a
            // half-step (45s) to 50s even with Slider.NoSnap.
            verify(progress.coordinatePending);
            mouseClick(slider,sliderX(0.5),slider.height/2);
            compare(first.positionWrites,2,"one external update and one new seek");
            fuzzyCompare(first.position,30,1);
            compare(progress.coordinatePending,false);
        }
        function test_external_seek_glides_and_pointer_takes_over_immediately() {
            const slider = progress.slider;
            const handle = slider.handle;
            const start = handle.x;
            theme.travel = 12;
            theme.motionEnabled = true;
            first.position = 180;
            const target = slider.leftPadding + 0.75 * (slider.availableWidth - handle.width);
            verify(handle.x < target, "an external seek starts from the previous painted position");
            tryVerify(() => handle.x > start && handle.x < target);
            mousePress(slider, sliderX(0.25), slider.height / 2);
            mouseMove(slider, sliderX(0.5), slider.height / 2);
            const direct = slider.leftPadding + slider.visualPosition * (slider.availableWidth - handle.width);
            const painted = handle.x;
            mouseRelease(slider, sliderX(0.5), slider.height / 2);
            fuzzyCompare(painted, direct, 0.01, "pointer input bypasses the glide");
            compare(first.positionWrites, 2, "one external update and one pointer commit");
        }

        function test_reducing_motion_during_an_external_seek_settles_the_handle() {
            const slider = progress.slider;
            const handle = slider.handle;
            theme.travel = 12;
            theme.motionEnabled = true;
            first.position = 180;
            theme.reducedMotion = true;
            const target = slider.leftPadding + slider.visualPosition * (slider.availableWidth - handle.width);
            fuzzyCompare(handle.x, target, 0.01);
            wait(80);
            fuzzyCompare(handle.x, target, 0.01);
        }
        function test_touch_seek_and_keyboard_use_selected_step() {
            const slider = progress.slider;
            const touch = touchEvent(slider);
            touch.press(0, slider, sliderX(0.125), slider.height / 2).commit();
            touch.move(0, slider, sliderX(0.5), slider.height / 2).commit();
            wait(20);
            compare(first.positionWrites, 0);
            touch.release(0, slider, sliderX(0.5), slider.height / 2).commit();
            tryCompare(first, "positionWrites", 1);
            fuzzyCompare(first.position, 120, 1);
            first.position = 100;
            first.positionWrites = 0;
            theme.mediaSeekStep = 15;
            slider.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(first.position, 115);
            compare(first.positionWrites, 1);
            keyClick(Qt.Key_Left);
            compare(first.position, 100);
        }
        function test_key_release_cannot_commit_physical_scrub_data() {
            return [{tag:"mouse",touch:false},{tag:"touch",touch:true}];
        }
        function test_key_release_cannot_commit_physical_scrub(data) {
            const slider=progress.slider;
            slider.forceActiveFocus(Qt.TabFocusReason);
            const y=slider.height/2, start=sliderX(0.125), target=sliderX(0.75);
            const finger=data.touch?touchEvent(slider):null;
            if (finger) finger.press(0,slider,start,y).commit();
            else mousePress(slider,start,y);
            try {
                if (finger) finger.move(0,slider,target,y).commit();
                else mouseMove(slider,target,y);
                tryVerify(()=>progress.previewActive && slider.pressed);
                fuzzyCompare(progress.previewPosition,180,1);
                for (const key of [Qt.Key_A,Qt.Key_PageUp,Qt.Key_Left,Qt.Key_Right,Qt.Key_Home,Qt.Key_End]) {
                    for (const modifiers of [Qt.NoModifier,Qt.ControlModifier,Qt.ShiftModifier]) {
                        keyClick(key,modifiers);
                        verify(slider.pressed && progress.editing);
                        fuzzyCompare(progress.previewPosition,180,1);
                        compare(first.positionWrites,0);
                    }
                }
            } finally {
                if (finger) finger.release(0,slider,target,y).commit();
                else mouseRelease(slider,target,y);
            }
            tryCompare(first,"positionWrites",1);
            fuzzyCompare(first.position,180,1);
            compare(progress.editing,false);
        }
        function test_native_keyboard_owner_survives_unrelated_release() {
            const slider=progress.slider;
            first.position=100;
            first.positionWrites=0;
            theme.mediaSeekStep=15;
            slider.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Right);
            try {
                compare(slider.pressed,true);
                compare(progress.previewPosition,115);
                for (const key of [Qt.Key_A,Qt.Key_PageUp,Qt.Key_Left,Qt.Key_End]) {
                    keyClick(key);
                    compare(slider.pressed,true);
                    compare(progress.previewPosition,115);
                    compare(first.positionWrites,0);
                }
            } finally { keyRelease(Qt.Key_Right); }
            compare(first.positionWrites,1);
            compare(first.position,115);
            keyClick(Qt.Key_Right,Qt.ControlModifier);
            compare(first.positionWrites,1);
            keyClick(Qt.Key_Left);
            compare(first.positionWrites,2);
            compare(first.position,100);
        }
        function test_seek_drag_escape_restores_live_position_without_write() {
            const slider = progress.slider;
            slider.forceActiveFocus(Qt.TabFocusReason);
            mousePress(slider, sliderX(0.125), slider.height / 2);
            mouseMove(slider, sliderX(0.75), slider.height / 2);
            verify(progress.editing);
            fuzzyCompare(progress.previewPosition, 180, 1);
            // A jump must not commit the pointer's unfinished edit.
            verify(!progress.jumpTo(240));
            keyClick(Qt.Key_End);
            compare(first.positionWrites, 0);
            verify(progress.editing);
            fuzzyCompare(progress.previewPosition, 180, 1);
            keyClick(Qt.Key_Escape);
            verify(progress.invalidated);
            compare(progress.previewPosition, 30);
            fuzzyCompare(progress.paintedPosition, 30 / 240, 0.01);
            first.position = 40;
            first.positionWrites = 0;
            mouseMove(slider, sliderX(0.5), slider.height / 2);
            compare(progress.previewPosition, 40);
            fuzzyCompare(progress.paintedPosition, 40 / 240, 0.01);
            mouseRelease(slider, sliderX(0.5), slider.height / 2);
            compare(first.positionWrites, 0);
            compare(first.position, 40);
            compare(progress.editing, false);
            tryCompare(slider, "value", 40);
            // A fresh keyboard gesture remains available after cancellation.
            keyClick(Qt.Key_End);
            compare(first.position, 240);
            compare(first.positionWrites, 1);
        }
        function test_foam_scrub_fixed_plane_and_motion_policy() {
            theme.travel = 12;
            theme.motionEnabled = true;
            const slider = progress.slider;
            const handle = slider.handle;
            const body = findChild(progress, "mediaSeekFoamBody");
            const bed = findChild(progress, "mediaSeekContactBed");
            const rail = findChild(progress, "mediaSeekRail");
            const fill = findChild(progress, "mediaSeekFill");
            verify(!!body && !!bed);
            const size = handle.width;
            mousePress(slider, sliderX(0.125), slider.height / 2);
            tryVerify(() => body.width > size + 1);
            compare(handle.width, size);
            compare(handle.height, size);
            compare(handle.scale, 1);
            fuzzyCompare(body.width * body.height - (4 - Math.PI) * body.radius * body.radius,
                Math.PI * size * size / 4, 0.01);
            mouseMove(slider, sliderX(0.75), slider.height / 2);
            fuzzyCompare(rail.x + fill.width, handle.x + size / 2, 0.01);
            compare(first.positionWrites, 0);
            theme.highContrast = true;
            tryCompare(bed, "visible", false);
            theme.reducedMotion = true;
            tryCompare(progress, "foamPressure", 0);
            fuzzyCompare(body.width, size, 0.001);
            fuzzyCompare(body.height, size, 0.001);
            verify(progress.previewActive);
            mouseRelease(slider, sliderX(0.75), slider.height / 2);
            compare(first.positionWrites, 1);
        }
        function test_disabled_seek_retires_preview_and_cannot_commit_on_release() {
            theme.travel = 12;
            theme.motionEnabled = true;
            const slider = progress.slider;
            mousePress(slider, sliderX(0.125), slider.height / 2);
            mouseMove(slider, sliderX(0.75), slider.height / 2);
            verify(progress.previewActive);
            tryVerify(() => progress.foamPressure > 0.5);
            progress.enabled = false;
            tryCompare(progress, "inputActive", false);
            compare(progress.previewActive, false);
            compare(progress.foamPressure, 0);
            compare(first.positionWrites, 0);
            fuzzyCompare(progress.paintedPosition, 30 / 240, 0.001);
            verify(!progress.jumpTo(200));
            mouseRelease(slider, sliderX(0.75), slider.height / 2);
            compare(first.positionWrites, 0);
            progress.enabled = true;
            tryCompare(progress, "inputActive", true);
            mouseClick(slider, sliderX(0.5), slider.height / 2);
            compare(first.positionWrites, 1);
            fuzzyCompare(first.position, 120, 1);
        }

        function test_window_visibility_retires_seek_and_artwork_data() {
            return [{tag: "hidden", visibility: Window.Hidden},
                    {tag: "minimized", visibility: Window.Minimized}];
        }
        function test_window_visibility_retires_seek_and_artwork(data) {
            const host = presentedMediaFactory.createObject(null, {theme: theme, media: media});
            verify(!!host, "Component exists");
            try {
                const bar = findChild(host, "hostedMediaSeek");
                const cover = findChild(host, "hostedMediaArtwork");
                verify(!!bar && !!cover, "Object exists");
                tryCompare(bar, "visible", true);
                tryCompare(cover, "showingArtwork", true);
                const slider = bar.slider;
                const target = slider.leftPadding + slider.handle.width / 2
                    + 0.75 * (slider.availableWidth - slider.handle.width);
                theme.travel = 12;
                theme.motionEnabled = true;
                mousePress(slider, slider.width / 2, slider.height / 2);
                mouseMove(slider, target, slider.height / 2);
                tryCompare(bar, "previewActive", true);
                host.visibility = data.visibility;
                tryCompare(bar, "inputActive", false);
                compare(bar.previewActive, false);
                compare(bar.foamPressure, 0);
                fuzzyCompare(bar.paintedPosition, 30 / 240, 0.001);
                compare(findChild(cover, "mediaArtworkImage").source.toString(), "");
                verify(!bar.beginEdit());
                verify(!bar.jumpTo(200));
                host.visibility = Window.Windowed;
                tryCompare(bar, "inputActive", true);
                tryCompare(cover, "showingArtwork", true);
                mouseRelease(slider, target, slider.height / 2);
                tryCompare(first, "positionWrites", 0);
                verify(bar.jumpTo(120));
                compare(first.positionWrites, 1);
                compare(first.position, 120);
            } finally {
                host.close();
                host.destroy();
            }
        }

        function test_seek_jump_refuses_hidden_and_nonfinite_target() {
            verify(!progress.jumpTo(NaN));
            verify(!progress.jumpTo(Infinity));
            progress.visible = false;
            try {
                verify(!progress.jumpTo(0));
                compare(first.positionWrites, 0);
            } finally {
                progress.visible = true;
            }
            verify(progress.jumpTo(0));
            compare(first.position, 0);
            compare(first.positionWrites, 1);
        }
        function test_seek_terminal_publication_retires_restored_plane_data() {
            return [{tag:"editing"}, {tag:"moved"}];
        }
        function test_seek_terminal_publication_retires_restored_plane(data) {
            const slider = progress.slider;
            mousePress(slider, sliderX(0.125), slider.height / 2);
            mouseMove(slider, sliderX(0.75), slider.height / 2);
            verify(progress.editing && progress.movedDuringEdit);
            let revoked = false;
            const change = () => {
                if (revoked) return;
                revoked = true;
                first.length = 120;
                first.length = 240;
                verify(!progress.beginEdit());
            };
            const signal = data.tag === "editing" ? progress.editingChanged : progress.movedDuringEditChanged;
            signal.connect(change);
            try {
                mouseRelease(slider, sliderX(0.75), slider.height / 2);
            } finally {
                signal.disconnect(change);
            }
            verify(revoked);
            compare(first.positionWrites, 0);
            compare(progress.editing, false);
            compare(progress.terminalEdit, null);
            verify(progress.jumpTo(80));
            compare(first.position, 80);
            compare(first.positionWrites, 1);
        }
        function test_same_track_duration_change_discards_in_progress_seek() {
            const slider = progress.slider;
            const key = media.trackKey;
            mousePress(slider, sliderX(0.125), slider.height / 2);
            mouseMove(slider, sliderX(0.75), slider.height / 2);
            verify(progress.editing && !progress.invalidated);
            first.length = 120;
            compare(media.trackKey, key);
            verify(progress.invalidated);
            first.length = 240;
            verify(progress.invalidated, "restoring the old duration does not restore the old intent");
            mouseRelease(slider, sliderX(0.75), slider.height / 2);
            compare(first.positionWrites, 0);
            compare(first.position, 30);
            tryCompare(slider, "value", 30);
            verify(progress.jumpTo(120));
            compare(first.position, 120);
            compare(first.positionWrites, 1);
        }
        function test_subsecond_clip_uses_the_full_rail() {
            first.length = 0.5;
            first.position = 0.25;
            const slider = progress.slider;
            tryCompare(slider, "to", 0.5);
            tryCompare(slider, "value", 0.25);
            fuzzyCompare(progress.paintedPosition, 0.5, 0.001);
            first.positionWrites = 0;
            verify(progress.jumpTo(0.5));
            compare(first.position, 0.5);
            tryCompare(progress, "paintedPosition", 1);
            compare(first.positionWrites, 1);
        }
        function test_track_change_discards_in_progress_seek() {
            const slider = progress.slider;
            mousePress(slider, sliderX(0.125), slider.height / 2);
            mouseMove(slider, sliderX(0.75), slider.height / 2);
            first.uniqueId += 1;
            first.length = 300;
            first.position = 5;
            first.positionWrites = 0;
            mouseRelease(slider, sliderX(0.75), slider.height / 2);
            compare(first.positionWrites, 0, "old-track gesture must not seek the newly playing track");
            compare(first.position, 5);
            compare(progress.editing, false);
            tryCompare(slider, "value", 5);
        }
        function test_player_change_discards_in_progress_seek() {
            Mpris.players.values = [first, second];
            const slider = progress.slider;
            mousePress(slider, sliderX(0.125), slider.height / 2);
            mouseMove(slider, sliderX(0.75), slider.height / 2);
            media.cyclePlayer();
            mouseRelease(slider, sliderX(0.75), slider.height / 2);
            compare(first.positionWrites, 0);
            compare(second.positionWrites, 0, "old-player gesture must not seek the selected player");
            compare(media.player, second);
        }
        function test_record_placeholder_respects_quality_without_claiming_album_art() {
            const placeholder = findChild(artwork, "mediaArtworkPlaceholder");
            const record = findChild(artwork, "mediaArtworkRecord");
            verify(placeholder && record);
            artwork.active = true;
            verify(record.visible);
            compare(artwork.showingArtwork, false);
            verify(artwork.Accessible.name.includes("앨범 표지 없음"));
            theme.graphicsQuality = "simple";
            tryCompare(record, "visible", false);
            verify(placeholder.visible);
            theme.graphicsQuality = "balanced";
            tryCompare(record, "visible", true);
            theme.highContrast = true;
            tryCompare(record, "visible", false);
            theme.highContrast = false;
            tryCompare(record, "visible", true);
            artwork.artworkUrl = Qt.resolvedUrl("shell/icons/play.svg").toString();
            tryCompare(artwork, "showingArtwork", true, 2000);
            verify(!record.visible);
            verify(!placeholder.visible);
            artwork.active = false;
            compare(findChild(artwork, "mediaArtworkImage").source.toString(), "");
            tryCompare(artwork, "showingArtwork", false);
            verify(placeholder.visible);
        }
        function test_artwork_arrival_stays_in_rounded_tile_and_hidden_cover_is_released() {
            artwork.artworkUrl = Qt.resolvedUrl("shell/icons/play.svg").toString();
            artwork.active = true;
            const cover = findChild(artwork,"mediaArtworkImage");
            tryCompare(artwork,"showingArtwork",true,2000);
            for (const dimensions of [[64,64,14],[48,48,24],[32,20,16],[8,8,4]]) {
                artwork.width=dimensions[0]; artwork.height=dimensions[1]; artwork.radius=dimensions[2];
                const r=Math.min(artwork.radius,artwork.width/2,artwork.height/2);
                for (const shift of [0,3,12,-3]) {
                    artwork.arrivalShift=shift;
                    artwork.arrivalScale=1.2;
                    for (const x of [0,cover.width]) for (const y of [0,cover.height]) {
                        const p=cover.mapToItem(artwork,x,y);
                        const dx=Math.max(0,r-p.x,p.x-(artwork.width-r));
                        const dy=Math.max(0,r-p.y,p.y-(artwork.height-r));
                        verify(p.x>=-0.001 && p.y>=-0.001 && p.x<=artwork.width+0.001 && p.y<=artwork.height+0.001);
                        verify(Math.hypot(dx,dy)<=r+0.001,"cover corner remains inside rounded silhouette");
                    }
                }
            }
            artwork.visible=false;
            compare(cover.source.toString(),"");
            artwork.width=64; artwork.height=64; artwork.radius=14;
            artwork.visible=true;
            tryCompare(artwork,"showingArtwork",true,2000);
            artwork.active=false;
            compare(cover.source.toString(),"");
        }
        function test_artwork_policy_and_empty_fallback() {
            for (const policy of ["", "unknown", "off"])
                compare(artwork.permittedSource("file:///tmp/cover.png", policy),"");
            compare(artwork.permittedSource("https://example.test/cover.png", "local"), "");
            compare(artwork.permittedSource("file://remote-host/cover.png", "local"), "");
            compare(artwork.permittedSource("file:///tmp/cover.png", "local"), "file:///tmp/cover.png");
            compare(artwork.permittedSource("file://localhost/tmp/cover.png", "local"), "file:///tmp/cover.png");
            // C28: players often send local paths unencoded.
            compare(artwork.permittedSource("file:///home/u/My Music/cover.jpg", "local"),
                    "file:///home/u/My%20Music/cover.jpg");
            compare(artwork.permittedSource("file:///home/u/My%20Music/cover.jpg", "local"),
                    "file:///home/u/My%20Music/cover.jpg", "already encoded paths stay as they are");
            compare(artwork.permittedSource("file:///a/b\ncover.jpg", "local"), "");
            compare(artwork.permittedSource("https://example.test/a cover.png", "all"), "");
            compare(artwork.permittedSource("file:///tmp/cover.png", "off"), "");
            compare(artwork.permittedSource("https://example.test/cover.png", "all"), "https://example.test/cover.png");
            for (const url of ["data:image/svg+xml,anything", "ftp://example.test/cover.png",
                               "https://user:password@example.test/cover.png", "https://example.test/cover\n.png"])
                compare(artwork.permittedSource(url, "all"), "");
            artwork.artworkUrl = "https://example.test/cover.png";
            theme.mediaArtworkMode = "all";
            compare(findChild(artwork, "mediaArtworkImage").source.toString(), "", "hidden artwork does not make a request");
            compare(artwork.showingArtwork, false);
            theme.mediaArtworkMode = "local";
            artwork.artworkUrl = Qt.resolvedUrl("shell/icons/play.svg").toString();
            artwork.active = true;
            tryCompare(artwork, "showingArtwork", true, 2000, "permitted local artwork loads");
            artwork.artworkUrl = "";
            tryCompare(artwork, "showingArtwork", false, 1000, "empty artwork restores the placeholder");
        }
        function test_shared_card_pause_selection_and_narrow_controls() {
            Mpris.players.values = [first, second];
            verify(media.selectPlayerInstance(first));
            card.width = 232;
            wait(30);
            mouseClick(findChild(card, "mediaCardToggle"));
            compare(first.toggles, 1);
            compare(card.player, first, "the control center retains the island's paused player");
            compare(media.paused, true);
            for (const name of ["mediaCardPrevious", "mediaCardToggle", "mediaCardNext",
                               "mediaCardSeekBack", "mediaCardSeekForward"]) {
                const button = findChild(card, name);
                const point = button.mapToItem(card, 0, 0);
                verify(button.width >= 48 && button.height >= 48, name + " touch target");
                verify(point.x >= 0 && point.x + button.width <= card.width + 1, name + " fits narrow card");
                verify(point.y >= 0 && point.y + button.height <= card.height + 1, name + " fits height");
            }
            compare(findChild(card, "mediaCardAlbum").text, first.trackAlbum);
            mouseClick(findChild(card, "mediaCardSeekForward"));
            compare(first.position, 40);
            first.canSeek = false;
            compare(findChild(card, "mediaCardSeekForward").enabled, false);
            compare(findChild(card, "mediaSeekSlider").enabled, false);
            mouseClick(findChild(card, "mediaCardPlayerNext"));
            compare(media.player, second);
            card.media = null;
            verify(card.present, "a standalone card supplies its own MediaState");
            compare(card.player, second, "standalone fallback prefers the playing app");
        }
            function test_a_newly_playing_player_takes_over_from_a_paused_one() {
            second.playbackState = MprisPlaybackState.Paused;
            Mpris.players.values = [first, second];
            compare(media.player, first);
            media.toggle();
            compare(first.isPlaying, false);
            compare(media.player, first, "the pause button can be pressed again to resume");
            compare(media.preferredPlayer, "", "using the controls pins nothing");
            second.playbackState = MprisPlaybackState.Playing;
            compare(media.player, second, "a player that starts playing is shown");
            media.toggle();
            compare(media.player, second);
            first.playbackState = MprisPlaybackState.Playing;
            compare(media.player, first);
        }
        function test_playing_beats_paused_by_default() {
            first.playbackState = MprisPlaybackState.Paused;
            Mpris.players.values = [first, second];
            compare(media.player, second, "a playing player before a paused one listed first");
            second.playbackState = MprisPlaybackState.Paused;
            compare(media.player, second, "nothing jumps when everything is paused");
        }
        function test_pausing_one_of_two_playing_keeps_it_until_something_new_plays() {
            Mpris.players.values = [first, second];
            compare(media.player, first);
            media.toggle();
            compare(media.player, first, "already playing elsewhere does not take over");
            second.playbackState = MprisPlaybackState.Paused;
            compare(media.player, first);
            second.playbackState = MprisPlaybackState.Playing;
            compare(media.player, second, "playing again is new playback");
        }
        function test_next_and_previous_do_not_pin() {
            second.playbackState = MprisPlaybackState.Paused;
            Mpris.players.values = [first, second];
            media.next();
            media.previous();
            compare(media.preferredPlayer, "");
            first.playbackState = MprisPlaybackState.Paused;
            second.playbackState = MprisPlaybackState.Playing;
            compare(media.player, second);
        }
        function test_explicit_choice_is_kept_until_the_player_goes() {
            first.playbackState = MprisPlaybackState.Paused;
            Mpris.players.values = [first, second];
            compare(media.player, second);
            verify(media.selectPlayer(first.dbusName));
            compare(media.player, first);
            compare(media.pinned, true);
            second.playbackState = MprisPlaybackState.Paused;
            second.playbackState = MprisPlaybackState.Playing;
            compare(media.player, first, "an explicit choice is not overridden by new playback");
            verify(!media.selectPlayer("org.mpris.MediaPlayer2.missing"));
            compare(media.player, first);
            Mpris.players.values = [second];
            compare(media.preferredPlayer, "", "the choice ends with its player");
            Mpris.players.values = [first, second];
            compare(media.player, second, "and does not come back with it");
            media.cyclePlayer();
            compare(media.player, first);
            compare(media.preferredPlayer, first.dbusName, "the swap button is an explicit choice");
        }
        function test_restarted_pinned_player_returns_to_automatic_mode() {
            second.playbackState = MprisPlaybackState.Paused;
            replacement.playbackState = MprisPlaybackState.Paused;
            Mpris.players.values = [first, second];
            verify(media.selectPlayerInstance(second));
            verify(media.pinned);
            compare(media.player,second);
            Mpris.players.values = [first,replacement];
            compare(media.preferredPlayer,"");
            verify(!media.pinned);
            compare(media.player,first);
            verify(media.selectPlayerInstance(replacement));
            compare(media.player,replacement);
            verify(media.pinned);
        }
        function test_recent_choice_does_not_transfer_to_restarted_player() {
            Mpris.players.values = [second,first];
            media.toggle();
            compare(media.player,second);
            verify(!second.isPlaying);
            replacement.playbackState = MprisPlaybackState.Paused;
            Mpris.players.values = [replacement,first];
            compare(media.recentPlayer,"");
            compare(media.player,first);
            verify(!media.pinned);
        }
        function test_restarted_playing_peer_takes_over_recent_paused_player() {
            Mpris.players.values = [first,second];
            media.toggle();
            compare(media.player,first);
            verify(!first.isPlaying);
            Mpris.players.values = [first,replacement];
            compare(media.player,replacement);
            compare(media.recentPlayer,"");
            verify(!media.pinned);
        }
        function test_explicit_pin_can_return_to_automatic_selection() {
            first.playbackState = MprisPlaybackState.Paused;
            Mpris.players.values = [first, second];
            verify(media.selectPlayer(first.dbusName));
            compare(media.player, first);
            verify(media.pinned);
            verify(media.releasePlayer());
            compare(media.preferredPlayer, "");
            compare(media.recentPlayer, "");
            compare(media.playingAtChoice.length, 0);
            compare(media.player, second, "return to the currently playing app");
            verify(!media.pinned);
            verify(!media.releasePlayer(), "already automatic is a no-op");
            second.playbackState = MprisPlaybackState.Paused;
            compare(media.player, second, "with everything paused the last shown app stays");
            first.playbackState = MprisPlaybackState.Playing;
            compare(media.player, first);
        }
        function test_card_pin_toggle_works_with_keyboard_and_a_single_player() {
            const button = findChild(card, "mediaCardSelectionMode");
            verify(button.visible);
            verify(button.width >= 48 && button.height >= 48);
            compare(button.text, "현재 재생기 고정");
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(media.pinned);
            compare(button.text, "고정 해제 · 자동 선택");
            first.playbackState = MprisPlaybackState.Paused;
            Mpris.players.values = [first, second];
            compare(media.player, first);
            keyClick(Qt.Key_Return);
            verify(!media.pinned);
            compare(media.player, second);
            compare(button.text, "현재 재생기 고정");
            compare(button.activeFocus, true, "the mode action keeps focus");
            card.width = 232;
            wait(20);
            const point = button.mapToItem(card, 0, 0);
            verify(point.x >= 0 && point.x + button.width <= card.width + 1);
            Mpris.players.values = [];
            compare(button.visible, false);
            verify(!media.togglePlayerSelection());
        }
        function test_direct_player_selection_rejects_replaced_instance() {
            Mpris.players.values = [first, second, third];
            verify(media.selectPlayerInstance(third));
            compare(media.player, third);
            verify(media.pinned);
            Mpris.players.values = [first, replacement, third];
            verify(!media.selectPlayerInstance(second));
            compare(media.player, third);
            verify(!media.selectPlayerInstance(null));
            verify(media.selectPlayerInstance(replacement));
            compare(media.player, replacement);
        }
        function test_direct_picker_keyboard_selects_any_player_and_restores_focus() {
            Mpris.players.values = [first, second, third];
            card.width = 232;
            const opener = findChild(card, "mediaCardPickerToggle");
            verify(opener.visible);
            opener.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(card.pickerOpen);
            const row = findChild(card, "mediaPicker_" + third.dbusName);
            verify(row && row.visible);
            verify(row.width >= 48 && row.height >= 48);
            verify(row.label.includes(third.identity));
            verify(row.label.includes(third.trackTitle));
            row.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(media.player, third);
            verify(media.pinned);
            verify(!card.pickerOpen);
            verify(opener.activeFocus);
            keyClick(Qt.Key_Return);
            findChild(card, "mediaPicker_" + first.dbusName).forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            verify(!card.pickerOpen);
            verify(opener.activeFocus);
            compare(media.player, third);
            findChild(card, "mediaCardSelectionMode").click();
            verify(!media.pinned);
        }
        function test_direct_picker_keeps_rows_on_metadata_and_list_changes() {
            Mpris.players.values = [first, second, third];
            const opener = findChild(card, "mediaCardPickerToggle");
            opener.click();
            const row = findChild(card, "mediaPicker_" + third.dbusName);
            row.forceActiveFocus(Qt.TabFocusReason);
            const before = third.trackTitle;
            third.trackTitle = "변경된 곡";
            verify(row.label.includes("변경된 곡"));
            Mpris.players.values = [third, first, replacement];
            compare(findChild(card, "mediaPicker_" + third.dbusName), row);
            verify(row.activeFocus);
            third.trackTitle = before;
            const old = findChild(card, "mediaPicker_" + replacement.dbusName);
            old.forceActiveFocus(Qt.TabFocusReason);
            Mpris.players.values = [third, first, second];
            tryVerify(() => opener.activeFocus);
            verify(findChild(card, "mediaPicker_" + second.dbusName) !== old);
            Mpris.players.values = [first];
            verify(!card.pickerOpen);
            verify(!opener.visible);
        }
        function test_picker_motion_retains_rows_and_disables_outgoing_input() {
            Mpris.players.values = [first, second, third];
            theme.travel = 12;
            theme.motionEnabled = true;
            theme.fades = true;
            const opener = findChild(card, "mediaCardPickerToggle");
            const body = findChild(card, "mediaPickerBody");
            const pose = findChild(card, "mediaPickerTransition");
            opener.click();
            tryVerify(() => body.visible && pose.running);
            const row = findChild(card, "mediaPicker_" + third.dbusName);
            verify(row !== null);
            tryCompare(pose, "running", false, 3000);
            opener.click();
            verify(body.visible && !body.enabled);
            compare(findChild(card, "mediaPicker_" + third.dbusName), row);
            opener.click();
            verify(body.enabled);
            compare(findChild(card, "mediaPicker_" + third.dbusName), row);
            theme.reducedMotion = true;
            tryCompare(pose, "running", false);
            compare(body.progress, 1);
            compare(pose.poseScale, 1);
            compare(pose.poseY, 0);
            opener.click();
            compare(body.progress, 0);
            tryVerify(() => findChild(card, "mediaPicker_" + third.dbusName) === null, 1000);
        }
        function test_direct_picker_rotation_keeps_focus_and_visual_order() {
            Mpris.players.values = [first, second, third];
            const opener = findChild(card, "mediaCardPickerToggle");
            opener.click();
            const a = findChild(card, "mediaPicker_" + first.dbusName);
            const b = findChild(card, "mediaPicker_" + second.dbusName);
            const c = findChild(card, "mediaPicker_" + third.dbusName);
            verify(a && b && c);
            const y = item => item.mapToItem(card, 0, 0).y;
            tryVerify(() => y(a) < y(b) && y(b) < y(c));
            a.forceActiveFocus(Qt.TabFocusReason);
            Mpris.players.values = [second, third, first];
            tryVerify(() => y(b) < y(c) && y(c) < y(a));
            compare(findChild(card, "mediaPicker_" + first.dbusName), a);
            compare(findChild(card, "mediaPicker_" + second.dbusName), b);
            compare(findChild(card, "mediaPicker_" + third.dbusName), c);
            verify(a.activeFocus);
            Mpris.players.values = [first, second, third];
            tryVerify(() => y(a) < y(b) && y(b) < y(c));
            compare(findChild(card, "mediaPicker_" + first.dbusName), a);
            compare(findChild(card, "mediaPicker_" + second.dbusName), b);
            compare(findChild(card, "mediaPicker_" + third.dbusName), c);
            verify(a.activeFocus);
            keyClick(Qt.Key_Return);
            compare(media.player, first);
            verify(media.pinned);
            verify(!card.pickerOpen);
            verify(opener.activeFocus);
        }
        function test_picker_navigation_and_hidden_session_do_not_redirect() {
            Mpris.players.values = [first, second, third];
            verify(media.selectPlayer(first.dbusName));
            const opener = findChild(card, "mediaCardPickerToggle");
            opener.click();
            const a = findChild(card, "mediaPicker_" + first.dbusName);
            const b = findChild(card, "mediaPicker_" + second.dbusName);
            const c = findChild(card, "mediaPicker_" + third.dbusName);
            a.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            verify(b.activeFocus);
            keyClick(Qt.Key_End);
            verify(c.activeFocus);
            keyClick(Qt.Key_Home);
            verify(a.activeFocus);
            const expected = card.choiceSnapshot(second);
            card.visible = false;
            verify(!card.pickerOpen);
            verify(!card.choosePlayer(second, expected));
            tryCompare(findChild(card,"mediaPickerTransition"),"running",false);
            card.visible = true;
            opener.click();
            verify(card.pickerOpen);
            verify(!card.choosePlayer(second, expected));
            compare(media.player, first);
            Mpris.players.values = [first,replacement,third];
            verify(!card.choosePlayer(replacement, expected));
            const row = findChild(card, "mediaPicker_" + replacement.dbusName);
            row.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(media.player,replacement);
            verify(opener.activeFocus);
        }
        function test_held_picker_choice_cannot_survive_close_and_reopen() {
            Mpris.players.values = [first, second, third];
            verify(media.selectPlayer(first.dbusName));
            theme.travel = 12;
            theme.motionEnabled = true;
            theme.fades = true;
            const opener = findChild(card,"mediaCardPickerToggle");
            opener.click();
            const pose = findChild(card,"mediaPickerTransition");
            tryCompare(pose,"running",false,3000);
            const row = findChild(card,"mediaPicker_" + second.dbusName);
            waitForRendering(card);
            mousePress(row,row.width/2,row.height/2);
            verify(row.pressed);
            const epoch = card.pickerEpoch;
            card.closePicker(false);
            verify(!card.pickerOpen);
            opener.click();
            verify(card.pickerEpoch !== epoch);
            mouseRelease(row,row.width/2,row.height/2);
            compare(media.player,first);
            verify(card.pickerOpen);
            tryCompare(pose,"running",false,3000);
            mouseClick(row,row.width/2,row.height/2);
            compare(media.player,second);
            verify(!card.pickerOpen);
        }

        function test_playback_mark_follows_observed_playback_and_yields_on_narrow_card() {
            const mark = findChild(card, "mediaCardPlaybackMark");
            verify(mark !== null);
            tryCompare(mark, "visible", true);
            const playingSource = mark.source.toString();
            verify(playingSource.endsWith("/play.svg"));
            first.playbackState = MprisPlaybackState.Paused;
            tryVerify(() => mark.source.toString().endsWith("/pause.svg"));
            compare(first.toggles, 0);
            card.width = 232;
            tryCompare(mark, "visible", false);
            verify(findChild(card, "mediaCardStatus").text.startsWith("일시 정지"));
            card.width = 360;
            tryCompare(mark, "visible", true);
            Mpris.players.values = [];
            tryCompare(mark, "visible", false);
        }
        function test_card_names_the_position_and_next_player() {
            Mpris.players.values = [first, second];
            const status = findChild(card, "mediaCardStatus");
            const swap = findChild(card, "mediaCardPlayerNext");
            compare(status.text, "재생 중 · 테스트 재생기 · 1/2");
            compare(swap.label, "다른 재생기(으)로 전환");
            verify(swap.width >= 48 && swap.height >= 48);
            mouseClick(swap);
            compare(media.player, second);
            compare(status.text, "재생 중 · 다른 재생기 · 2/2");
            compare(swap.label, "테스트 재생기(으)로 전환");
            Mpris.players.values = [first];
            compare(status.text, "재생 중 · 테스트 재생기");
            compare(swap.visible, false);
        }
        function test_seek_bar_keys_spoken_value_focus_ring_and_target() {
            first.length = 185;
            first.position = 80;
            const slider = findChild(progress, "mediaSeekSlider");
            compare(progress.spokenValue, "1분 20초 / 3분 5초");
            verify(slider.Accessible.description.indexOf("1분 20초 / 3분 5초") === 0);
            verify(slider.height >= 48, "seek bar touch target");
            const ring = findChild(progress, "mediaSeekFocusRing");
            verify(!ring.visible);
            slider.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => ring.visible, 1000, "keyboard focus draws a ring");
            keyClick(Qt.Key_Right);
            compare(first.position, 90, "the arrows move by the seek step");
            keyClick(Qt.Key_End);
            compare(first.position, 185);
            keyClick(Qt.Key_Home);
            compare(first.position, 0);
            compare(progress.spokenValue, "0초 / 3분 5초");
            first.canSeek = false;
            keyClick(Qt.Key_End);
            compare(first.position, 0, "a player that cannot seek ignores End");
        }
        function test_remaining_media_time_tracks_preview_and_reflows() {
            first.length = 3725;
            first.position = 300;
            const remaining = findChild(progress, "mediaRemainingLabel");
            const narrow = findChild(progress, "mediaRemainingNarrowLabel");
            const slider = findChild(progress, "mediaSeekSlider");
            tryCompare(remaining, "text", "남은 0:57:05");
            verify(remaining.visible);
            verify(slider.Accessible.description.includes("57분 5초 남음"));
            verify(findChild(card, "mediaRemainingLabel").visible);
            tryVerify(() => remaining.visible && !narrow.visible);
            progress.width = 140;
            tryVerify(() => !remaining.visible && narrow.visible);
            compare(narrow.text, "남은 0:57:05");
            progress.width = 320;
            tryVerify(() => remaining.visible && !narrow.visible);
            const writes = first.positionWrites;
            progress.beginEdit();
            progress.draftPosition = 3724.8;
            compare(remaining.text, "남은 0:00:01");
            compare(first.positionWrites, writes, "preview must not seek");
            progress.cancelEdit();
            compare(remaining.text, "남은 0:57:05");
            progress.finishEdit();
            compare(first.positionWrites, writes, "cancelled preview must not seek");
            first.position = 3725;
            tryCompare(remaining, "text", "남은 0:00:00");
            first.lengthSupported = false;
            tryVerify(() => !remaining.visible && !narrow.visible);
            verify(!slider.Accessible.description.includes("남음"));
            first.lengthSupported = true;
            first.position = 80;
            first.length = 185;
            tryCompare(remaining, "text", "남은 01:45");
        }
        function test_hour_long_and_unknown_length_times() {
            first.length = 3725;
            first.position = 300;
            compare(findChild(progress, "mediaPositionLabel").text, "0:05:00");
            compare(findChild(progress, "mediaDurationLabel").text, "1:02:05");
            first.lengthSupported = false;
            first.position = 4000;
            compare(progress.durationKnown, false);
            compare(findChild(progress, "mediaSeekSlider").visible, false, "nothing to scrub on a live stream");
            compare(findChild(progress, "mediaPositionLabel").text, "1:06:40", "a stream still counts up");
            compare(findChild(progress, "mediaDurationLabel").text, "--:--");
            compare(progress.spokenValue, "1시간 6분 40초 / 길이 알 수 없음");
            verify(!progress.jumpTo(0));
            compare(first.position, 4000);
            verify(findChild(card, "mediaCardSeek").visible, "the card shows a stream's elapsed time");
            first.positionSupported = false;
            verify(!findChild(card, "mediaCardSeek").visible);
        }
        function test_missing_or_broken_artwork_keeps_the_placeholder() {
            const placeholder = findChild(artwork, "mediaArtworkPlaceholder");
            artwork.title = "작은 하루";
            artwork.active = true;
            verify(placeholder.visible);
            compare(artwork.Accessible.name, "작은 하루 앨범 표지 없음");
            ignoreWarning(/.*missing-cover.*/);
            artwork.artworkUrl = Qt.resolvedUrl("shell/icons/missing-cover.png").toString();
            tryCompare(findChild(artwork, "mediaArtworkImage"), "status", Image.Error, 2000);
            verify(placeholder.visible, "a cover that fails to load shows the placeholder");
            compare(artwork.showingArtwork, false);
            artwork.artworkUrl = Qt.resolvedUrl("shell/icons/play.svg").toString();
            tryCompare(artwork, "showingArtwork", true, 2000);
            verify(!placeholder.visible);
            compare(artwork.Accessible.name, "작은 하루 앨범 표지");
            artwork.title = "";
        }
        function test_long_title_elides_but_reads_in_full() {
            const full = "🍡 아주아주긴한글제목이줄바꿈할곳도없이계속이어지는노래🎧🎧🎧 그리고 또 이어지는 부제목 👩‍👩‍👧‍👦 끝";
            first.trackTitle = full;
            first.trackArtist = "아주 긴 이름을 가진 마시멜로 합창단과 친구들 🎶 그리고 손님들";
            card.width = 232;
            const title = findChild(card, "mediaCardTitle");
            const artist = findChild(card, "mediaCardArtist");
            tryVerify(() => title.truncated, 1000, "a long title is elided on a narrow card");
            verify(title.lineCount <= 2);
            compare(title.Accessible.name, full);
            compare(artist.Accessible.name, first.trackArtist);
            first.trackTitle = "아주 긴 한글 곡 제목으로 작은 화면에서도 제목과 버튼을 확인합니다";
            first.trackArtist = "마시멜로";
        }
    }
}
