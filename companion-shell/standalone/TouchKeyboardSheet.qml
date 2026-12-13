// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import ".." as Shell

// What the app keyboard's window draws: the shared key grid on a plain band
// along the bottom edge. It holds no text; every key goes to `keyboard`.
Item {
    id: sheet
    required property var theme
    // TouchKeyboardState, or a stand-in with presented, press(key),
    // commitComposition() and hide().
    required property var keyboard
    readonly property bool shown: !!keyboard && keyboard.presented === true
    // The closing motion still needs its window.
    readonly property bool settling: revealPose.running
    readonly property int margin: 8
    // The screen width, so the height is already right before the window is
    // first mapped and its own width is still unknown.
    property real widthHint: 0
    // Wide screens keep the keys within reach instead of stretching them.
    readonly property real gridWidth: Math.max(0, Math.min((width > 0 ? width : widthHint) - 2 * margin, 860))
    implicitHeight: grid.implicitHeight + 2 * margin

    Shell.MotionStyle { id: motion; theme: sheet.theme; channel: "sheet" }

    Rectangle {
        id: band
        objectName: "touchKeyboardBand"
        anchors.fill: parent
        color: sheet.theme.paper
        opacity: revealPose.fadeAmount
        transform: Translate { y: motion.spatial ? revealPose.poseY : 0 }
        Accessible.role: Accessible.Pane
        Accessible.name: "화면 자판"
        // A tap between two keys stays here and never reaches the app below.
        TapHandler {}

        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: sheet.theme.highContrast ? 2 : 1
            color: sheet.theme.highContrast ? sheet.theme.ink : sheet.theme.tint
            Accessible.ignored: true
        }
        // The shell's sheet recipe, rising from the bottom edge. With reduced
        // motion there is no travel and the band only fades.
        Shell.MotionTransition {
            id: revealPose
            objectName: "touchKeyboardMotion"
            style: motion
            shown: sheet.shown
            animateOnCompleted: false
            entryX: 0
            exitX: 0
            entryY: motion.travel
            exitY: motion.travel
            entryScale: 1
            exitScale: 1
        }
        TouchKeyboard {
            id: grid
            objectName: "touchKeyboardKeys"
            appMode: true
            theme: sheet.theme
            enabled: sheet.shown
            width: sheet.gridWidth
            height: Math.min(implicitHeight, Math.max(0, sheet.height - 2 * sheet.margin))
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: sheet.margin
            onKeyPressed: key => sheet.keyboard.press(key)
            onLayoutSwitched: sheet.keyboard.commitComposition()
            onDismissed: sheet.keyboard.hide()
        }
    }
}
