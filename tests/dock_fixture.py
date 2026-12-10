#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Load the real dock in Qt Quick without a Wayland compositor.

Only native window/layer/mask declarations are removed. The layout, bindings,
pointer handlers, animations and dock state functions come from ScreenShell.qml
on every run; this fixture must not grow a second implementation of the dock.
Compositor input regions themselves still need the native smoke test.
"""
from pathlib import Path
import re


def qml_block(source: str, start: int) -> tuple[str, int]:
    """Find a balanced QML object/function while ignoring strings and comments."""
    brace = source.index("{", start)
    depth = 0
    quote = ""
    comment = ""
    escaped = False
    i = brace
    while i < len(source):
        char = source[i]
        pair = source[i:i + 2]
        if comment == "//":
            if char == "\n":
                comment = ""
        elif comment == "/*":
            if pair == "*/":
                comment = ""
                i += 1
        elif quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif pair in ("//", "/*"):
            comment = pair
            i += 1
        elif char in ("'", '"', "`"):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start:i + 1], i + 1
        i += 1
    raise ValueError("Unterminated dock fixture block")


def function(source: str, name: str) -> str:
    start = source.index("    function " + name + "(")
    return qml_block(source, start)[0]


def prepare_dock_fixture(source_path: Path, destination: Path) -> None:
    source = source_path.read_text(encoding="utf-8")
    color_start = source.index("    function backdropColor(")
    color_end = source.index('    property string page:', color_start)
    colors = source[color_start:color_end]
    # Existing shader guard tests deliberately override capability. Keep that
    # writable fixture seam while retaining the production binding by default.
    colors = colors.replace("readonly property bool dockBlurAvailable:", "property bool dockBlurAvailable:")
    start = source.index("    PanelWindow {\n        id: dock\n")
    dock, _ = qml_block(source, start)
    dock = dock.replace("PanelWindow {", "Rectangle {", 1)
    start = dock.index("        mask: Region {")
    _, end = qml_block(dock, start)
    dock = dock[:start] + dock[end:]
    dock = re.sub(r"(?m)^        (?:screen|exclusionMode|BackgroundEffect\.blurRegion|WlrLayershell\.(?:namespace|layer)):[^\n]*\n", "", dock)
    dock = re.sub(r"(?m)^        WlrLayershell\.keyboardFocus:[^\n]*\n(?: {20,}[^\n]*\n)*", "", dock)
    dock = dock.replace("anchors.bottom: true", "anchors.bottom: parent.bottom\n        anchors.horizontalCenter: parent.horizontalCenter", 1)
    # Names expose real controls to the test without changing their behavior.
    for name in ("dock", "dockBody", "dockRow", "dockApps", "dockHome", "dockWindows", "pinnedScroll", "pinnedRow", "edgeArea", "edgeSwipe", "dockSwipe", "bubble"):
        dock = dock.replace("id: " + name + "\n", "id: " + name + '\n' + ' ' * 16 + 'objectName: "' + name + '"\n', 1)
    dock = dock.replace("id: pinned\n", 'id: pinned\n                        objectName: "pinned-" + row.entry.id\n', 1)
    dock = dock.replace("id: choice\n", 'id: choice\n                            objectName: "dockMenuChoice-" + index\n', 1)

    begin = source.index("    readonly property bool dockPinned:")
    end = source.index("    IpcHandler {", begin)
    state = source[begin:end]
    # Some helpers already belong to the extracted state block. Do not add
    # them twice when a production function moves into that block.
    names = ("captureSheetSource", "openPage", "togglePage", "openCalendar", "openAppSearch",
             "closeSheet", "retireStartHint", "refreshWindows", "launchPinned",
             "togglePinned", "switchWorkspace")
    methods = "\n".join(function(source, name) for name in names
                        if not re.search(r"(?m)^    function " + re.escape(name) + r"\(", state))
    destination.write_text('''import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import "design.js" as Design
import "ThemeCatalog.js" as Catalog
import "motion.js" as Motion
import "ReachLayout.js" as Reach
import "ListSync.js" as ListSync
import "DockCandy.js" as DockCandy
import "DockEntries.js" as DockEntries
import "icons/Fluent.js" as Fluent
import "app-icons" as Artwork
import "app-launch" as AppLaunch

Item {
    id: scene
    required property var targetScreen
    required property var theme
    property var startupReveal: null
    property var sessionExtras: null
    function finishStartup() {}
    function rememberFocusReturn() {}
    // Native colour bindings are copied verbatim from ScreenShell below.
    property bool fullscreenWindow: false
    property string activeAppId: ""
    property bool notificationBusy: false
    property bool blurAvailable: false
    property bool pairingRequested: false
    property string page: ""
    property rect sheetSourceRect: Qt.rect(0, 0, 0, 0)
    property real sheetSourceRadius: 0
    MotionStyle { id: panelMotion; theme: scene.theme; channel: "sheet" }
    // Native chip windows are not part of this dock-only fixture.
    QtObject { id: lead; property bool visible: false }
    QtObject { id: top; property bool visible: false }
    property string actionMessage: ""
    property bool calendarOpen: false
    property int sessionExtrasRequest: 0
    property string initialQuery: ""
    property string homeAction: "home"
    property var pinnedEntries: []
    property string lastAction: ""
    property string lastArgument: ""
    property var shortcuts: []
    property var actionQueue: []
    function runAction(verb, argument) { lastAction = verb; lastArgument = argument || ""; }
    QtObject { id: overlay; property bool visible: scene.page !== "" }
    QtObject { id: content; property var item: null }
    property alias pageContent: content
    QtObject { id: action; property bool running: false }
    QtObject { id: readSound; property bool running: false }
    QtObject { id: readWindows; property bool running: false }
    QtObject { id: windowState; property var item: null }
    QtObject { id: leadSwipe; function cancel() {} }
    QtObject { id: statusSwipe; function cancel() {} }
    QtObject { id: island; function collapse() {} }
    property string islandNotice: ""
    property var islandNoticeAction: null
    function showNotice(text, action) { islandNoticeAction = action || null; islandNotice = text; }
    Timer { id: firstNotice; interval: 9000; onTriggered: scene.islandNotice = "" }
    property alias firstNoticeTimer: firstNotice
    AppLaunch.AppLauncher {
        id: pinnedLauncher
        onLaunchFailed: (appId, appName, message) => scene.handleLaunchFailure(appId, appName, message)
    }
    property alias appLauncher: pinnedLauncher
    property alias launches: pinnedLauncher.launches
''' + colors + state + "\n" + methods + "\n" + dock + "\n}\n", encoding="utf-8")
