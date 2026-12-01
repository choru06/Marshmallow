// SPDX-License-Identifier: MIT
import QtQuick
import org.kde.plasma.plasmoid
import "Palettes.js" as Palettes

WallpaperItem {
    id: root

    readonly property var palette: Palettes.entries[Palettes.indexOf(configuration?.Palette)]
    readonly property bool portrait: height > width
    accentColor: palette.accent
    loading: artwork.status === Image.Loading

    Rectangle {
        anchors.fill: parent
        color: root.palette.view
    }

    Image {
        id: artwork
        anchors.fill: parent
        source: Qt.resolvedUrl("../images/" + root.palette.id + (root.portrait ? "-Portrait.svg" : "-Landscape.svg"))
        sourceSize.width: Math.max(1, Math.ceil(Math.max(width, height * (root.portrait ? 0.625 : 1.6))))
        fillMode: Image.PreserveAspectCrop
        horizontalAlignment: Image.AlignRight
        verticalAlignment: Image.AlignBottom
        asynchronous: true
        cache: false
    }
}
