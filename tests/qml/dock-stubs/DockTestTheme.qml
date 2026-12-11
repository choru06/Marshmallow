// SPDX-License-Identifier: MIT
import QtQuick

QtObject {
    id: testTheme
    property color card: "#fff0f0"
    property color paper: "#fff8f8"
    property color tint: "#f5d1d8"
    property color pressed: "#eec4cc"
    property color hover: "#fbe9ec"
    property color berry: "#934358"
    property color secondary: "#7b5d66"
    property color ink: "#493239"
    property bool isDark: false
    property bool motionEnabled: true
    property bool reducedMotion: false
    property bool fades: true
    property bool touchGesturesEnabled: true
    property string reachHand: "off"
    property real motionStrength: 1
    property string motionBase: "house"
    property string motionDessert: "marshmallow"
    property var motionOverrides: ({})
    property int durationLimit: 80
    readonly property real travel: motionEnabled && !reducedMotion ? 12 : 0
    property int radius: 16
    property string fontFamily: "sans"
    property var typeScale: ({caption: 13, control: 15, body: 16})
    property bool dockAutoHide: true
    property var pinnedApps: []
    property bool styleApps: false
    property string flavour: "Strawberry"
    property bool tipsSeen: true
    property bool startHintShown: false
    property string material: "milk"
    property string decoration: "none"
    property var effectLayers: []
    property var surfaceMaterials: ({})
    property int surfaceRoundness: 16
    property int shadowStrength: 100
    property int glossStrength: 60
    property bool highContrast: false
    property string graphicsQuality: "balanced"
    function fontAxes(weight) { return {}; }
    function duration(ms) { return motionEnabled ? Math.min(ms, durationLimit) : 0; }
    function surfaceColor(blur, role) { return paper; }
    function setOption(key, value) { testTheme[key] = value; }
}
