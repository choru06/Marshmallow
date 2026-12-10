pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland
import "WidgetLayout.js" as WidgetLayout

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
    readonly property bool keyboardActive: viewport.activeFocus && viewport.Window.active
    // Dismissal belongs to this desktop session and does not change any card settings.
    property bool emptyDismissed: false
    readonly property bool empty: !!shell.targetScreen && theme.desktopWidget && board.shownIds.length === 0 && !emptyDismissed
    readonly property bool showEmpty: empty && emptyCard.item !== null
        && emptyCard.width >= 220 && emptyCard.implicitHeight <= board.fitHeight
    screen: shell.targetScreen
    visible: !!shell.targetScreen && theme.desktopWidget && (board.shownIds.length > 0 || showEmpty)
    anchors.top: !bottomSide
    anchors.bottom: bottomSide
    anchors.left: !rightSide
    anchors.right: rightSide
    // Below the top bar, and below the island's own row on a narrow output.
    margins.top: Math.max(64, Math.ceil(Number(shell.islandRowBottom) || 0) - pad)
    margins.bottom: 88
    margins.left: 8
    margins.right: 8
    // The cards always fit between the top bar and the dock: more columns when
    // there is room, compact cards when there is not, whole cards left out last.
    implicitWidth: Math.max(1, viewport.width + 2 * pad)
    implicitHeight: Math.max(1, viewport.height + 2 * pad)
    color: "transparent"
    // The bounding viewport also contains gutters and unused column tails.
    // Only the actual card rectangles participate in the Wayland input mask.
    mask: Region {
        CardInputRegion { key: "clock" }
        CardInputRegion { key: "timer" }
        CardInputRegion { key: "memo" }
        CardInputRegion { key: "media" }
        CardInputRegion { key: "calendar" }
        CardInputRegion { key: "tasks" }
        CardInputRegion { key: "weather" }
        CardInputRegion { key: "system" }
        CardInputRegion { key: "shortcuts" }
        CardInputRegion { key: "dday" }
        CardInputRegion { key: "habit" }
        CardInputRegion { key: "" }
    }
    component CardInputRegion: Region {
        required property string key
        readonly property var bounds: desktop.inputRect(key)
        x: bounds.x
        y: bounds.y
        width: bounds.width
        height: bounds.height
    }
    function inputRect(key) {
        const empty = WidgetLayout.pixelInputRect(null,0,0);
        if (!desktop.visible || !board.presentationActive || !viewport.visible
                || viewport.opacity <= 0) return empty;
        const item = key === "" ? (showEmpty && emptyCard.item ? emptyCard : null) : board.inputItem(key);
        if (!item || !item.visible || item.opacity <= 0) return empty;
        // mapToItem is not reactive: read the real geometry and transform
        // properties so the binding tracks both startup and card motion.
        const tracked = [item.x,item.y,item.width,item.height,item.scale,
            viewport.x,viewport.y,viewport.width,viewport.height,viewport.scale,
            viewport.transformOrigin,startupTranslation.y,
            board.x,board.y,board.width,board.height,
            key === "" ? 0 : item.inputTranslationX,
            key === "" ? 0 : item.inputTranslationY];
        if (!tracked.every(Number.isFinite) || item.scale <= 0 || viewport.scale <= 0)
            return empty;
        const rect = item.mapToItem(desktop.contentItem,0,0,item.width,item.height);
        return WidgetLayout.pixelInputRect(rect,desktop.width,desktop.height);
    }
    exclusionMode: ExclusionMode.Ignore
    // Desktop content: KWin keeps a "desktop" surface while Show Desktop hides the windows.
    WlrLayershell.namespace: "desktop"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
    WlrLayershell.layer: WlrLayer.Bottom

    FocusScope {
        id: viewport
        opacity: desktop.shell.startupReveal ? desktop.shell.startupReveal.widgets : 1
        scale: desktop.shell.startupReveal ? desktop.shell.startupReveal.widgetsScale : 1
        transformOrigin: desktop.bottomSide ? Item.Bottom : Item.Top
        transform: Translate {
            id: startupTranslation
            y: desktop.shell.startupReveal ? desktop.shell.startupReveal.widgetsY : 0
        }
        x: desktop.pad
        y: desktop.pad
        width: desktop.showEmpty ? emptyCard.width : board.implicitWidth
        height: desktop.showEmpty ? emptyCard.implicitHeight : board.implicitHeight
        WidgetBoard {
            id: board
            width: implicitWidth
            visible: !desktop.showEmpty
            // A collapsed work area must not switch the desktop to an
            // unconstrained scrolling layout as more cards are enabled.
            fitToAvailableSpace: true
            fitWidth: Math.max(0, (desktop.shell.targetScreen ? desktop.shell.targetScreen.width : 0) - desktop.margins.left - desktop.margins.right - 2 * desktop.pad)
            fitHeight: Math.max(0, (desktop.shell.targetScreen ? desktop.shell.targetScreen.height : 0) - desktop.margins.top - desktop.margins.bottom - 2 * desktop.pad)
            alignBottom: desktop.bottomSide
            alignRight: desktop.rightSide
            // Below application windows: a maximized or fullscreen window hides it.
            presentationActive: desktop.shell.expandedWindow !== true && desktop.shell.fullscreenWindow !== true
            shell: desktop.shell
            media: desktop.media
        }
        Loader {
            id: emptyCard
            active: desktop.empty
            visible: desktop.showEmpty
            width: Math.min(320, board.fitWidth)
            sourceComponent: Rectangle {
                objectName: "desktopCardsEmptyState"
                implicitHeight: message.implicitHeight + 32
                color: Qt.rgba(desktop.theme.card.r, desktop.theme.card.g, desktop.theme.card.b,
                    desktop.theme.reduceTransparency === true || desktop.theme.highContrast === true ? 1 : desktop.theme.isDark ? 0.78 : 0.82)
                radius: 16
                border.width: desktop.theme.highContrast === true ? 2 : 1
                border.color: desktop.theme.highContrast === true ? desktop.theme.ink
                    : Qt.rgba(desktop.theme.ink.r, desktop.theme.ink.g, desktop.theme.ink.b, 0.10)
                Rectangle {
                    anchors.top: parent.top
                    anchors.topMargin: 1
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: 16
                    anchors.rightMargin: 16
                    height: 1
                    color: Qt.rgba(1, 1, 1, desktop.theme.isDark ? 0.16 : 0.64)
                    visible: desktop.theme.highContrast !== true && desktop.theme.reduceTransparency !== true
                    Accessible.ignored: true
                }

                ColumnLayout {
                    id: message
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 16
                    spacing: 8
                    Item {
                        Layout.fillWidth: true
                        implicitHeight: mascot.implicitHeight
                        Mascot {
                            id: mascot
                            theme: desktop.theme
                            anchors.centerIn: parent
                            width: implicitWidth
                            height: implicitHeight
                            presentationActive: false
                            Accessible.ignored: true
                        }
                        TouchButton {
                            objectName: "dismissDesktopCardsEmptyState"
                            theme: desktop.theme
                            text: "×"
                            label: "바탕 화면 카드 안내 닫기"
                            plain: true
                            curve: 12
                            anchors.top: parent.top
                            anchors.right: parent.right
                            onClicked: desktop.emptyDismissed = true
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "바탕 화면에 놓을 카드를 골라 보세요"
                        wrapMode: Text.Wrap
                        horizontalAlignment: Text.AlignHCenter
                        color: desktop.theme.ink
                        font.family: desktop.theme.fontFamily
                        font.pixelSize: desktop.theme.typeScale.control
                    }
                    TouchButton {
                        objectName: "chooseDesktopCards"
                        theme: desktop.theme
                        Layout.alignment: Qt.AlignHCenter
                        text: "카드 고르기"
                        accent: true
                        curve: 12
                        onClicked: desktop.shell.openCustomization("widgets")
                    }
                }
            }
        }
    }
    // One report carries both measured rectangles and omitted IDs. A fresh
    // token is issued for every screen attachment, including a move back to
    // an earlier screen name. Late updates from a retired token are ignored.
    readonly property var layoutReport: theme.desktopWidget ? board.layoutReport : null
    readonly property string screenKey: shell.targetScreen ? String(shell.targetScreen.name) : ""
    property string layoutScreen: ""
    property double layoutOwner: 0
    property bool layoutReportingReady: false
    function publishLayout() {
        if (!layoutReportingReady || !theme || typeof theme.reportWidgetLayout !== "function"
                || typeof theme.allocateWidgetLayoutOwner !== "function") return;
        if (layoutScreen !== screenKey) {
            if (layoutScreen && layoutOwner && typeof theme.releaseWidgetLayout === "function")
                theme.releaseWidgetLayout(layoutScreen,layoutOwner);
            layoutScreen = screenKey;
            layoutOwner = layoutScreen ? theme.allocateWidgetLayoutOwner() : 0;
        }
        if (layoutScreen && layoutOwner)
            theme.reportWidgetLayout(layoutScreen,layoutReport,layoutOwner);
    }
    onLayoutReportChanged: publishLayout()
    onScreenKeyChanged: publishLayout()
    Component.onCompleted: {
        layoutReportingReady = true;
        publishLayout();
    }
    Component.onDestruction: {
        layoutReportingReady = false;
        if (layoutScreen && layoutOwner && theme && typeof theme.releaseWidgetLayout === "function")
            theme.releaseWidgetLayout(layoutScreen,layoutOwner);
    }
}
