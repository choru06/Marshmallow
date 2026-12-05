pragma ComponentBehavior: Bound
import QtQuick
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
    visible: !!shell.targetScreen && theme.desktopWidget && board.widgetIds.length > 0
    anchors.top: !bottomSide
    anchors.bottom: bottomSide
    anchors.left: !rightSide
    anchors.right: rightSide
    margins.top: 64
    margins.bottom: 88
    margins.left: 8
    margins.right: 8
    // The cards always fit between the top bar and the dock: more columns when
    // there is room, compact cards when there is not, whole cards left out last.
    implicitWidth: Math.max(1, board.implicitWidth + 2 * pad)
    implicitHeight: Math.max(1, board.implicitHeight + 2 * pad)
    color: "transparent"
    mask: Region { item: viewport }
    exclusionMode: ExclusionMode.Ignore
    // Desktop content: KWin keeps a "desktop" surface while Show Desktop hides the windows.
    WlrLayershell.namespace: "desktop"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
    WlrLayershell.layer: WlrLayer.Bottom

    Item {
        id: viewport
        opacity: desktop.shell.startupReveal ? desktop.shell.startupReveal.widgets : 1
        Behavior on opacity { enabled: !!desktop.shell.startupReveal && desktop.shell.startupReveal.enabled; NumberAnimation { duration: 180 } }
        x: desktop.pad
        y: desktop.pad
        width: board.implicitWidth
        height: board.implicitHeight
        WidgetBoard {
            id: board
            width: viewport.width
            fitWidth: Math.max(0, (desktop.shell.targetScreen ? desktop.shell.targetScreen.width : 0) - desktop.margins.left - desktop.margins.right - 2 * desktop.pad)
            fitHeight: Math.max(0, (desktop.shell.targetScreen ? desktop.shell.targetScreen.height : 0) - desktop.margins.top - desktop.margins.bottom - 2 * desktop.pad)
            alignBottom: desktop.bottomSide
            // Below application windows: a maximized or fullscreen window hides it.
            presentationActive: desktop.shell.expandedWindow !== true && desktop.shell.fullscreenWindow !== true
            shell: desktop.shell
            media: desktop.media
        }
    }
    // Settings name the cards this screen had to leave out.
    readonly property var omitted: theme.desktopWidget ? board.omittedIds : []
    readonly property string screenKey: shell.targetScreen ? String(shell.targetScreen.name) : ""
    property string reportedScreen: ""
    function reportOverflow(ids) {
        if (!theme || typeof theme.reportWidgetOverflow !== "function") return;
        if (reportedScreen && reportedScreen !== screenKey)
            theme.reportWidgetOverflow(reportedScreen, []);
        reportedScreen = screenKey;
        if (reportedScreen) theme.reportWidgetOverflow(reportedScreen, ids);
    }
    onOmittedChanged: reportOverflow(omitted)
    onScreenKeyChanged: reportOverflow(omitted)
    Component.onCompleted: reportOverflow(omitted)
    Component.onDestruction: {
        if (reportedScreen && theme && typeof theme.reportWidgetOverflow === "function")
            theme.reportWidgetOverflow(reportedScreen, []);
    }
}
