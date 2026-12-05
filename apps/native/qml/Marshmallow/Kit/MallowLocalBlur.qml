import QtQuick
import QtQuick.Effects

// Sample only a bounded crop of the explicit local decorative background,
// not the actual controls, document content, wallpaper or screen.
Item {
    id: root
    required property var backdrop
    required property real corner
    ShaderEffectSource {
        id: localTexture
        anchors.fill: parent
        sourceItem: root.backdrop
        sourceRect: Qt.rect(Math.max(0, (root.backdrop.width - root.width) / 2),
                            Math.max(0, (root.backdrop.height - root.height) / 2),
                            Math.min(root.width, root.backdrop.width), Math.min(root.height, root.backdrop.height))
        textureSize: Qt.size(Math.max(1, Math.ceil(width / 2)), Math.max(1, Math.ceil(height / 2)))
        hideSource: false
        live: true
        visible: false
    }
    Rectangle {
        id: roundedMask
        anchors.fill: parent
        color: "white"
        radius: root.corner
        layer.enabled: true
        visible: false
    }
    MultiEffect {
        anchors.fill: parent
        source: localTexture
        blurEnabled: true
        blur: 0.8
        blurMax: 32
        autoPaddingEnabled: false
        maskEnabled: true
        maskSource: roundedMask
        Accessible.ignored: true
    }
}
