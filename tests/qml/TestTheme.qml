// SPDX-License-Identifier: MIT
import QtQuick
import "TestPalettes.js" as Palettes

// Test-only settings backend. Palette values come from the shipped JSON files.
QtObject {
    id: fixture
    property string flavour: "Strawberry"
    property string appearanceMode: "light"
    property string material: "milk"
    property string fontChoice: "rounded"
    property string fontFamily: "NanumSquareRound"
    property bool animationsEnabled: false
    property bool reducedMotion: false
    property bool fades: false
    property bool dockAutoHide: true
    property bool desktopWidget: true
    property bool shellNotifications: false
    property bool styleApps: false
    property bool roundedEdges: true
    property real motionStrength: 1
    property real speed: 1
    property int motionDistance: 12
    property int edgeRadius: 16
    property int opacityPercent: 90
    property int radius: 16
    readonly property bool isDark: appearanceMode === "dark"
    readonly property bool requestedDark: isDark
    readonly property bool motionEnabled: animationsEnabled
    readonly property real travel: animationsEnabled && !reducedMotion ? motionDistance : 0
    readonly property var typeScale: ({caption: 13, control: 15, body: 16, section: 24, title: 34})
    readonly property var flavours: ["Strawberry", "Cream", "Lavender", "Mint"]
    readonly property var palettes: {
        const result = {};
        const source = isDark ? Palettes.dark : Palettes.light;
        for (const name of flavours) {
            const value = source[name];
            result[name] = {name: Palettes.light[name].ko, paper: value.view, card: value.card,
                            tint: value.tint, berry: value.accent, ink: value.ink, secondary: value.muted};
        }
        return result;
    }
    readonly property var palette: palettes[flavour]
    readonly property color paper: palette.paper
    readonly property color card: palette.card
    readonly property color tint: palette.tint
    readonly property color berry: palette.berry
    readonly property color ink: palette.ink
    readonly property color secondary: palette.secondary
    readonly property color hover: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.08))
    readonly property color pressed: Qt.tint(tint, Qt.rgba(berry.r, berry.g, berry.b, 0.15))
    function fontAxes(weight) { return {}; }
    function duration(ms) { return motionEnabled ? Math.round(ms / speed) : 0; }
    function setOption(key, value) { fixture[key] = value; }
}
