// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "WallpaperMedia.js" as Media

// QtMultimedia is deliberately absent from this file's imports. A machine
// without it can still load the wallpaper, settings, weather scene and GIFs.
Item {
    id: root
    clip: true
    Accessible.ignored: true
    property string source: ""
    property bool active: true
    property bool animated: true
    property bool reducedMotion: false
    property bool korean: (Qt.uiLanguage || Qt.locale().name).slice(0, 2) === "ko"
    readonly property var media: Media.inspectSource(source)
    readonly property bool motionAllowed: active && visible && animated && !reducedMotion
    readonly property string kind: media.kind
    readonly property bool ready: kind === "gif" ? gif.status === Image.Ready
        : video.item !== null && video.item.ready
    readonly property bool loading: kind === "gif" ? gif.status === Image.Loading
        : kind === "video" && ((videoComponent !== null && videoComponent.status === Component.Loading)
                                 || (video.item !== null && video.item.loading))
    readonly property string errorCode: media.error || (kind === "gif" && gif.status === Image.Error ? "gif-error"
        : kind === "video" && videoComponent !== null && videoComponent.status === Component.Error ? "video-unavailable"
        : video.item !== null ? video.item.errorCode : "")
    readonly property string error: Media.message(errorCode, korean)
    property var videoComponent: null

    function prepareVideo() {
        if (kind === "video" && active && visible && videoComponent === null)
            videoComponent = Qt.createComponent(Qt.resolvedUrl("VideoWallpaper.qml"), Component.Asynchronous);
    }
    onKindChanged: prepareVideo()
    onActiveChanged: prepareVideo()
    onVisibleChanged: prepareVideo()
    onMotionAllowedChanged: {
        if (motionAllowed && kind === "gif" && gif.status === Image.Ready && !gif.playing && gif.frameCount > 1)
            gif.playing = true;
    }
    Component.onCompleted: prepareVideo()

    AnimatedImage {
        id: gif
        objectName: "wallpaperGif"
        anchors.fill: parent
        source: root.kind === "gif" ? root.media.source : ""
        visible: root.kind === "gif" && status === Image.Ready
        fillMode: Image.PreserveAspectCrop
        sourceSize: Qt.size(Math.max(1, Math.min(2560, Math.ceil(root.width))),
                            Math.max(1, Math.min(2560, Math.ceil(root.height))))
        asynchronous: true
        cache: false
        paused: !root.motionAllowed
        // Also recover after selecting a still/single-frame GIF. The actual
        // playing state can change independently of a QML binding.
        onStatusChanged: if (status === Image.Ready) playing = true
        onPlayingChanged: {
            // Pre-6.12 AnimatedImage follows the GIF's own finite loop count.
            // Restart an ended animation without requiring the newer loops API.
            if (!playing && status === Image.Ready && frameCount > 1 && root.motionAllowed)
                Qt.callLater(function () { if (gif.status === Image.Ready && root.motionAllowed) gif.playing = true; });
        }
    }

    Loader {
        id: video
        objectName: "wallpaperVideoLoader"
        anchors.fill: parent
        active: root.kind === "video" && root.videoComponent !== null && root.videoComponent.status === Component.Ready
        sourceComponent: active ? root.videoComponent : null
        // A ready-bound parent visibility would feed back into the player's
        // motion policy while Qt changes Loaded/Buffering state synchronously.
        visible: root.kind === "video"
        onLoaded: {
            // Playback policy must be installed before source: a cached/local
            // file can report LoadedMedia synchronously while source is set.
            item.reducedMotion = Qt.binding(() => root.reducedMotion);
            item.animated = Qt.binding(() => root.animated);
            item.active = Qt.binding(() => root.active && root.visible);
            item.source = Qt.binding(() => root.media.source);
        }
    }
}
