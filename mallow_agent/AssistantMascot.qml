import QtQuick
import "MascotTint.js" as Tint

Item {
    id: root
    required property var theme
    property bool followTheme: true
    readonly property color accessoryColor: followTheme ? theme.accent : "#77737c"
    implicitWidth: 144
    implicitHeight: 158
    Accessible.ignored: true

    Canvas {
        id: artwork
        objectName: "sdMascotArtwork"
        anchors.fill: parent
        canvasSize: Qt.size(300, 328)
        readonly property url imageUrl: Qt.resolvedUrl("MallowSD.png")
        onImageLoaded: requestPaint()
        Component.onCompleted: loadImage(imageUrl)
        Connections {
            target: root
            function onAccessoryColorChanged() { artwork.requestPaint() }
            function onFollowThemeChanged() { artwork.requestPaint() }
        }
        onPaint: {
            const ctx = getContext("2d");
            ctx.clearRect(0, 0, canvasSize.width, canvasSize.height);
            if (!isImageLoaded(imageUrl)) return;
            ctx.drawImage(imageUrl, 0, 0, canvasSize.width, canvasSize.height);
            if (!root.followTheme) return;
            const image = ctx.getImageData(0, 0, canvasSize.width, canvasSize.height);
            const data = image.data;
            const color = root.accessoryColor;
            const accent = [color.r * 255, color.g * 255, color.b * 255];
            for (let y = 0; y < canvasSize.height; ++y) {
                for (let x = 0; x < canvasSize.width; ++x) {
                    const i = 4 * (y * canvasSize.width + x);
                    const p = Tint.tintPixel(data[i], data[i + 1], data[i + 2], data[i + 3],
                                             x / canvasSize.width, y / canvasSize.height, accent);
                    data[i] = p[0]; data[i + 1] = p[1]; data[i + 2] = p[2];
                }
            }
            ctx.putImageData(image, 0, 0);
        }
    }
}
