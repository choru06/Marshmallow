// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtMultimedia
import "WallpaperMedia.js" as Media

// Loaded only for a local video. Silence is enforced at both track and output
// level; the background never takes over music or notification audio.
Item {
    id: root
    property string source: ""
    property bool active: true
    property bool animated: true
    property bool reducedMotion: false
    readonly property var media: Media.inspectSource(source)
    readonly property bool motionAllowed: active && visible && animated && !reducedMotion && media.kind === "video"
    readonly property bool loading: player.mediaStatus === MediaPlayer.LoadingMedia
    readonly property bool ready: player.hasVideo && player.error === MediaPlayer.NoError
        && [MediaPlayer.LoadedMedia, MediaPlayer.BufferingMedia, MediaPlayer.BufferedMedia,
            MediaPlayer.StalledMedia, MediaPlayer.EndOfMedia].includes(player.mediaStatus)
    readonly property string errorCode: media.error || (player.error !== MediaPlayer.NoError
        || player.mediaStatus === MediaPlayer.InvalidMedia
        || (player.mediaStatus === MediaPlayer.LoadedMedia && !player.hasVideo) ? "video-error" : "")

    function syncPlayback() {
        if (motionAllowed && errorCode === "") player.play();
        else if (player.playbackState === MediaPlayer.PlayingState) player.pause();
    }
    onMotionAllowedChanged: syncPlayback()
    onErrorCodeChanged: if (errorCode !== "") syncPlayback()
    Component.onCompleted: syncPlayback()

    MediaPlayer {
        id: player
        objectName: "wallpaperVideoPlayer"
        source: root.media.kind === "video" ? root.media.source : ""
        loops: MediaPlayer.Infinite
        activeAudioTrack: -1
        activeSubtitleTrack: -1
        audioOutput: AudioOutput { muted: true; volume: 0 }
        videoOutput: output
        onSourceChanged: Qt.callLater(root.syncPlayback)
        onMediaStatusChanged: if (mediaStatus === MediaPlayer.LoadedMedia) root.syncPlayback()
    }
    VideoOutput {
        id: output
        anchors.fill: parent
        visible: root.ready && root.errorCode === ""
        fillMode: VideoOutput.PreserveAspectCrop
    }
}
