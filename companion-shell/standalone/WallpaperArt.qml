// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick

// Shared by the desktop, lock screen and static swatches. Only the selected
// artwork is instantiated. A plain ground costs a single rectangle.
Rectangle {
    id: art
    required property var colors
    required property string scene
    property real phase: 0
    readonly property real sway: Math.sin(phase * 2 * Math.PI)
    color: colors.base
    clip: true
    Accessible.ignored: true

    Loader {
        objectName: "wallpaperArtLoader"
        anchors.fill: parent
        active: art.visible && width > 0 && height > 0 && art.scene !== "solid"
        sourceComponent: art.scene === "ribbon" ? ribbon : hills
    }
    Component {
        id: hills
        WallpaperHills { colors: art.colors; sway: art.sway }
    }
    Component {
        id: ribbon
        WallpaperRibbon { colors: art.colors; sway: art.sway }
    }
}
