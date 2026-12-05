// SPDX-License-Identifier: MIT
pragma Singleton
import QtQml

QtObject {
    property bool ready: false
    property var defaultAudioSink: null
    property var defaultAudioSource: null
    property var preferredDefaultAudioSink: null
    property var preferredDefaultAudioSource: null
    property var nodes: ({values: []})
    property var links: ({values: []})
}
