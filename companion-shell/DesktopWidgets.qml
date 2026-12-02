pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Wayland

// Widgets live below application windows. Only their visible rectangle accepts
// input, so the surrounding desktop remains usable in every corner placement.
PanelWindow {
    id: desktop
    required property var shell
    property var media: null
    readonly property var theme: shell.theme
    readonly property int pad: 16
    readonly property bool rightSide: theme.widgetPosition.endsWith("right")
    readonly property bool bottomSide: theme.widgetPosition.startsWith("bottom")
    readonly property bool keyboardActive: board.activeFocus && board.Window.active
    screen: shell.targetScreen
    visible: theme.desktopWidget && board.widgetIds.length > 0
    anchors.top: !bottomSide
    anchors.bottom: bottomSide
    anchors.left: !rightSide
    anchors.right: rightSide
    margins.top: 64
    margins.bottom: 88
    margins.left: 8
    margins.right: 8
    implicitWidth: Math.max(1, Math.min(theme.widgetSize === "compact" ? 332 : 400, shell.targetScreen.width - 16))
    implicitHeight: Math.max(1, Math.min(board.implicitHeight + 2 * pad, shell.targetScreen.height - 152))
    color: "transparent"
    mask: Region { item: viewport }
    exclusionMode: ExclusionMode.Ignore
    // Desktop content: KWin keeps a "desktop" surface while Show Desktop hides the windows.
    WlrLayershell.namespace: "desktop"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
    WlrLayershell.layer: WlrLayer.Bottom

    FocusScrollView {
        id: viewport
        anchors.fill: parent
        anchors.margins: desktop.pad
        WidgetBoard {
            id: board
            width: viewport.availableWidth
            shell: desktop.shell
            media: desktop.media
        }
    }
}
