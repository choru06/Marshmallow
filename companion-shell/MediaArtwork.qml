// SPDX-License-Identifier: MIT
import QtQuick
import "icons/Fluent.js" as Fluent
import "NotificationPolicy.js" as Policy
import "ArtworkGeometry.js" as Geometry
import "ArtworkArrival.js" as Arrival

Rectangle {
    id: artwork
    required property var theme
    property string artworkUrl: ""
    property string title: ""
    property string mode: typeof theme.mediaArtworkMode === "string" ? theme.mediaArtworkMode : "local"
    property bool active: visible
    // A readiness-gated owner can explicitly preload while its placeholder is
    // visible. It must still revoke active when its presentation is hidden.
    property bool preloadForReady: false
    property color foreground: theme.ink
    property color backgroundColor: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.10)
    readonly property var coverFrame: Geometry.frame(width, height, radius)
    // Preload first: ready-gated owners must not depend on the visibility
    // that showingArtwork itself controls.
    readonly property bool presentationActive: Geometry.presentation(active, preloadForReady || visible, width, height)
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property real arrivalScale: 1
    property real arrivalShift: 0
    property real arrivalPhase: 1
    readonly property bool fadeAllowed: coverMotion.fade && coverMotion.duration("fade") > 0
        && theme.highContrast !== true && theme.reduceTransparency !== true
    readonly property var arrivalPose: Arrival.pose(showingArtwork, arrivalPhase, fadeAllowed)
    readonly property string allowedSource: permittedSource(artworkUrl, mode)
    readonly property bool showingArtwork: cover.status === Image.Ready && cover.source.toString() !== ""

    implicitWidth: 64
    implicitHeight: 64
    radius: 14
    color: backgroundColor
    Accessible.role: Accessible.Graphic
    // A missing or broken cover is announced as missing, not as a picture.
    Accessible.name: (title ? title + " " : "") + (showingArtwork ? "앨범 표지" : "앨범 표지 없음")

    function permittedSource(url, policy) {
        if (!["local", "all"].includes(policy) || typeof url !== "string" || url.length > 4096) return "";
        // A remote file authority is not a local file. Players often send local
        // paths unencoded ("My Music/cover.jpg"), so those are percent-encoded
        // the same way as notification images instead of being refused.
        if (/^file:\/\//i.test(url))
            return /^file:\/\/(?:\/|localhost\/)/i.test(url) ? Policy.safeImageSource(url) : "";
        // Do not resolve arbitrary provider schemes or data URLs from untrusted
        // MPRIS metadata either.
        if (/[\u0000-\u0020\\]/.test(url)) return "";
        if (policy === "all" && /^https?:\/\/[^\/@\s?#]+(?:[\/?#]|$)/i.test(url)) return url;
        return "";
    }

    // A recognizable record in the existing empty-cover slot, not invented
    // album art. The actual image, URL policy and accessibility remain intact.
    Item {
        id: placeholder
        objectName: "mediaArtworkPlaceholder"
        anchors.centerIn: parent
        width: Math.min(44, Math.max(0, Math.min(artwork.width, artwork.height) - 12))
        height: width
        // Keep the record behind a newly ready cover until its reveal has
        // enough visual mass. Both layers share one effects track.
        opacity: artwork.arrivalPose.placeholder
        visible: opacity > 0
        Accessible.ignored: true
        readonly property bool rich: width >= 32 && artwork.theme.highContrast !== true
            && artwork.theme.reduceTransparency !== true
            && (artwork.theme.effectiveGraphicsQuality || artwork.theme.graphicsQuality) !== "simple"
        readonly property real gloss: Number.isFinite(artwork.theme.glossStrength)
            ? Math.max(0, Math.min(100, artwork.theme.glossStrength)) / 100 : 0.6
        Rectangle {
            objectName: "mediaArtworkRecord"
            anchors.fill: parent
            radius: width / 2
            visible: placeholder.rich
            color: Qt.rgba(artwork.foreground.r, artwork.foreground.g, artwork.foreground.b, 0.13)
            border.width: 1
            border.color: Qt.rgba(artwork.foreground.r, artwork.foreground.g, artwork.foreground.b, 0.48)
            antialiasing: true
            gradient: placeholder.gloss > 0 ? recordFinish : null
            Gradient {
                id: recordFinish
                GradientStop { position: 0; color: Qt.rgba(artwork.foreground.r, artwork.foreground.g, artwork.foreground.b, 0.07) }
                GradientStop { position: 0.5; color: Qt.rgba(artwork.foreground.r, artwork.foreground.g, artwork.foreground.b, 0.13) }
                GradientStop { position: 1; color: Qt.rgba(artwork.foreground.r, artwork.foreground.g, artwork.foreground.b, 0.13 + 0.14 * placeholder.gloss) }
            }
            Rectangle {
                anchors.centerIn: parent
                width: parent.width * 0.82
                height: width
                radius: width / 2
                color: "transparent"
                border.width: 1
                border.color: Qt.rgba(artwork.foreground.r, artwork.foreground.g, artwork.foreground.b, 0.26)
                antialiasing: true
            }
            Rectangle {
                anchors.centerIn: parent
                width: parent.width * 0.61
                height: width
                radius: width / 2
                color: "transparent"
                border.width: 1
                border.color: Qt.rgba(artwork.foreground.r, artwork.foreground.g, artwork.foreground.b, 0.26)
                antialiasing: true
            }
        }
        ShellGlyph {
            anchors.centerIn: parent
            width: Math.min(placeholder.width, placeholder.rich ? 18 : 24)
            height: width
            theme: artwork.theme
            tone: artwork.foreground
            source: Fluent.urlFor("speaker")
        }
    }
    Image {
        id: cover
        objectName: "mediaArtworkImage"
        anchors.fill: parent
        anchors.margins: artwork.coverFrame.inset
        // Avoid network and disk work for folded islands and hidden pages.
        source: artwork.presentationActive ? artwork.allowedSource : ""
        asynchronous: true
        sourceSize.width: 160
        sourceSize.height: 160
        fillMode: Image.PreserveAspectCrop
        clip: true
        visible: artwork.showingArtwork
        opacity: artwork.arrivalPose.cover
        Accessible.ignored: true
        scale: Geometry.scale(artwork.arrivalScale)
        transform: Translate {
            y: Geometry.arrivalOffset(artwork.arrivalShift, artwork.coverFrame.shift, coverMotion.travel)
        }
    }
    MotionStyle {
        id: coverMotion
        theme: artwork.theme
        channel: "controls"
        onSignatureChanged: if (coverArrival) artwork.settleCover()
    }
    function settleCover() {
        coverArrival.stop();
        arrivalScale = 1;
        arrivalPhase = 1;
        arrivalShift = 0;
    }
    onPresentationActiveChanged: if (!presentationActive && coverArrival) settleCover()
    onFadeAllowedChanged: if (!fadeAllowed && coverArrival) settleCover()
    onShowingArtworkChanged: {
        if (!coverArrival) return;
        settleCover();
        if (showingArtwork && presentationActive && (coverMotion.spatial || fadeAllowed)) {
            arrivalPhase = fadeAllowed ? 0 : 1;
            coverArrival.start();
        }
    }
    ParallelAnimation {
        id: coverArrival
        NumberAnimation {
            target: artwork; property: "arrivalScale"
            from: coverMotion.spatial ? 0.96 : 1; to: 1
            duration: coverMotion.duration("enter")
            easing.type: Easing.BezierSpline
            easing.bezierCurve: coverMotion.bezierCurve("enter")
        }
        NumberAnimation {
            target: artwork; property: "arrivalShift"
            from: coverMotion.spatial ? Math.min(3, coverMotion.travel) : 0; to: 0
            duration: coverMotion.duration("enter")
            easing.type: Easing.BezierSpline
            easing.bezierCurve: coverMotion.bezierCurve("enter")
        }
        NumberAnimation {
            target: artwork; property: "arrivalPhase"
            from: artwork.fadeAllowed ? 0 : 1; to: 1
            duration: artwork.fadeAllowed ? coverMotion.duration("fade") : 0
            easing.type: Easing.BezierSpline
            easing.bezierCurve: coverMotion.bezierCurve("fade")
        }
    }
}
