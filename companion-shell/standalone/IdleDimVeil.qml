// SPDX-License-Identifier: MIT
import QtQuick

// The dim itself: a translucent black layer that eases in once an idle stage
// begins and vanishes at once when it ends (any input). It takes no input or
// focus; the surrounding window passes every event through.
Item {
    id: veil
    property var theme: null
    property bool shown: false
    // How dark the dimmed screen gets; the picture stays readable.
    property real depth: 0.6
    readonly property bool reduced: !theme || theme.animationsEnabled === false || theme.reducedMotion === true
    // Long and gentle so a reader notices before the screen goes off; with
    // reduced motion a short dissolve, never a jump into darkness.
    readonly property int fadeIn: reduced ? 200 : 1500
    opacity: 0
    visible: opacity > 0
    enabled: false
    activeFocusOnTab: false
    Accessible.ignored: true
    function sync() {
        fade.stop();
        if (shown) fade.restart();
        else opacity = 0;
    }
    onShownChanged: sync()
    Component.onCompleted: if (shown) sync()
    Rectangle {
        objectName: "idleDimShade"
        anchors.fill: parent
        color: "black"
        opacity: veil.depth
    }
    NumberAnimation {
        id: fade
        target: veil
        property: "opacity"
        to: 1
        duration: veil.fadeIn
        easing.type: Easing.InOutQuad
    }
}
