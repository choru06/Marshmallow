// SPDX-License-Identifier: MIT
import QtQuick
QtObject {
    enum PlaybackState { StoppedState, PlayingState, PausedState }
    enum MediaStatus { NoMedia, LoadingMedia, LoadedMedia, StalledMedia, BufferingMedia, BufferedMedia, EndOfMedia, InvalidMedia }
    enum Error { NoError, ResourceError, FormatError }
    enum Loop { Infinite = -1 }
    property url source
    property int loops: 1
    property int activeAudioTrack: 0
    property int activeSubtitleTrack: 0
    property var audioOutput: null
    property var videoOutput: null
    property int playbackState: MediaPlayer.StoppedState
    property int mediaStatus: MediaPlayer.NoMedia
    property int error: MediaPlayer.NoError
    property bool hasVideo: false
    function play() { if (source.toString() !== "") playbackState = MediaPlayer.PlayingState; }
    function pause() { playbackState = MediaPlayer.PausedState; }
    function stop() { playbackState = MediaPlayer.StoppedState; }
    onSourceChanged: {
        hasVideo = source.toString() !== "";
        error = MediaPlayer.NoError;
        mediaStatus = hasVideo ? MediaPlayer.LoadedMedia : MediaPlayer.NoMedia;
    }
}
