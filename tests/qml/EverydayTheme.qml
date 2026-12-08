// SPDX-License-Identifier: MIT
import QtQuick

// The existing Strawberry day/night palette and bundled font are used in previews.
QtObject {
    property bool isDark: false
    property color paper: isDark ? "#211B20" : "#FFF8F8"
    property color card: isDark ? "#382B31" : "#FFF0F0"
    property color tint: isDark ? "#613644" : "#F5D1D8"
    property color berry: isDark ? "#F4A9BD" : "#934358"
    property color ink: isDark ? "#F9EDE3" : "#493239"
    property color secondary: isDark ? "#D0B9BB" : "#7B5D66"
    property color hover: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.08))
    property color pressed: Qt.tint(tint, Qt.rgba(berry.r, berry.g, berry.b, 0.15))
    property color stroke: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.24))
    property bool motionEnabled: false
    property bool reducedMotion: true
    property bool roundedEdges: true
    property bool fades: false
    property int edgeRadius: 24
    property int radius: 16
    property real motionStrength: 1
    property real travel: 0
    property string fontFamily: "sans"
    property var typeScale: ({caption: 13, control: 15, body: 16})
    property var palette: ({name: "딸기우유"})
    property string memo: ""
    property string settingsMessage: ""
    property bool tipsSeen: true
    signal optionsSaved(var snapshot)
    signal optionsSaveFailed()
    function fontAxes(weight) { return {}; }
    function duration(ms) { return motionEnabled ? ms : 0; }
    function setOption(key, value) {}
}
