// SPDX-License-Identifier: MIT
import QtQuick
import "icons/Fluent.js" as Fluent

Rectangle {
    id: artwork
    required property var theme
    property string artworkUrl: ""
    property string title: ""
    property string mode: theme.mediaArtworkMode || "local"
    property bool active: visible
    property color foreground: theme.ink
    property color backgroundColor: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.10)
    readonly property string allowedSource: permittedSource(artworkUrl, mode)
    readonly property bool showingArtwork: cover.status === Image.Ready && cover.source.toString() !== ""

    implicitWidth: 64
    implicitHeight: 64
    radius: 14
    color: backgroundColor
    Accessible.role: Accessible.Graphic
    Accessible.name: title ? title + " 앨범 표지" : "앨범 표지"

    function permittedSource(url, policy) {
        if (policy === "off" || typeof url !== "string" || url.length > 4096
            || /[\u0000-\u0020\\]/.test(url)) return "";
        // A remote file authority is not a local file. Do not resolve arbitrary
        // provider schemes or data URLs from untrusted MPRIS metadata either.
        if (/^file:\/\/(?:\/|localhost\/)/i.test(url)) return url;
        if (policy === "all" && /^https?:\/\/[^\/@\s?#]+(?:[\/?#]|$)/i.test(url)) return url;
        return "";
    }

    ShellGlyph {
        anchors.centerIn: parent
        width: 24
        height: 24
        theme: artwork.theme
        tone: artwork.foreground
        source: Fluent.urlFor("speaker")
        visible: !artwork.showingArtwork
    }
    Image {
        id: cover
        objectName: "mediaArtworkImage"
        anchors.fill: parent
        anchors.margins: 6
        // Avoid network and disk work for folded islands and hidden pages.
        source: artwork.active ? artwork.allowedSource : ""
        asynchronous: true
        sourceSize.width: 160
        sourceSize.height: 160
        fillMode: Image.PreserveAspectCrop
        clip: true
        visible: artwork.showingArtwork
        Accessible.ignored: true
    }
}
