// SPDX-License-Identifier: MIT
import QtQuick

DockState {
    id: fixture
    dockPanel: dock
    DockScene { id: dock; scene: fixture }
    host: fixture
    legacyWindowState: null
    startHintTimer: firstNotice
    sheetVisible: page !== ""
    sheetItem: content.item
    actionRunning: false

    property bool dockBlurAvailable: false
    readonly property color dockColor: theme.surfaceColor(false, "dock")
    property var pinnedEntries: []
    property var sessionExtras: null
    property bool standaloneMode: false
    property bool notificationBusy: false
    property bool pullCommitting: false
    property string homeAction: "home"
    property var shortcuts: []
    property var actionQueue: []
    property string lastAction: ""
    property string lastArgument: ""
    property var islandNoticeAction: null
    readonly property int launches: appLauncher.launches
    property alias pageContent: content
    property alias firstNoticeTimer: firstNotice

    QtObject { id: content; property var item: null }
    Timer { id: firstNotice; interval: 9000; onTriggered: fixture.islandNotice = "" }

    function rememberFocusReturn() {}
    function refreshWindows() {}
    function collapseIsland() {}
    function chipSourceGeometry(origin) { return null; }
    function runAction(verb, argument) { lastAction = verb; lastArgument = argument || ""; }
    function showNotice(text, action) { islandNoticeAction = action || null; islandNotice = text; }
}
