// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import QtMultimedia
import "../../data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather" as Weather

// Deterministic service stand-ins exercise actual VideoWallpaper transport
// decisions without requiring Qt Multimedia or codecs in the basic CI job.
TestCase {
    id: test
    name: "OptionalWallpaperVideo"
    when: windowShown
    visible: true
    width: 640
    height: 400
    Component { id: wallpaperComponent; Weather.AnimatedWallpaper { width: 320; height: 240 } }
    function init() { failOnWarning(/.*/); }
    function test_local_video_is_lazy_silent_looping_and_pauses() {
        const object = createTemporaryObject(wallpaperComponent, test, {active: false, source: "/tmp/a local video.webm"});
        verify(object !== null);
        compare(object.videoComponent, null, "an initially inactive background does not load the video module");
        object.active = true;
        tryVerify(() => findChild(object, "wallpaperVideoPlayer") !== null);
        const player = findChild(object, "wallpaperVideoPlayer");
        tryCompare(player, "playbackState", MediaPlayer.PlayingState);
        compare(player.source.toString(), "file:///tmp/a local video.webm");
        compare(player.loops, MediaPlayer.Infinite);
        compare(player.activeAudioTrack, -1);
        compare(player.activeSubtitleTrack, -1);
        verify(player.audioOutput.muted);
        compare(player.audioOutput.volume, 0);
        object.reducedMotion = true;
        compare(player.playbackState, MediaPlayer.PausedState);
        object.reducedMotion = false;
        compare(player.playbackState, MediaPlayer.PlayingState);
        object.visible = false;
        compare(player.playbackState, MediaPlayer.PausedState);
        object.visible = true;
        object.animated = false;
        compare(player.playbackState, MediaPlayer.PausedState);
        object.animated = true;
        object.active = false;
        compare(player.playbackState, MediaPlayer.PausedState);
        object.active = true;
        compare(player.playbackState, MediaPlayer.PlayingState);
        player.error = MediaPlayer.FormatError;
        compare(object.errorCode, "video-error");
        verify(!object.ready);
        object.source = "https://example.org/movie.webm";
        compare(object.errorCode, "local-only");
        compare(findChild(object, "wallpaperVideoLoader").item, null);
    }
    function test_reduced_motion_prevents_initial_playback() {
        const object = createTemporaryObject(wallpaperComponent, test, {reducedMotion: true, source: "/tmp/local.webm"});
        verify(object !== null);
        tryVerify(() => findChild(object, "wallpaperVideoPlayer") !== null);
        const player = findChild(object, "wallpaperVideoPlayer");
        compare(player.playbackState, MediaPlayer.StoppedState);
        object.reducedMotion = false;
        tryCompare(player, "playbackState", MediaPlayer.PlayingState);
    }
}
