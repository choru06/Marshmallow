// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "DesktopPaletteLogic.js" as Palette
import "GroupProfileLogic.js" as Profiles

ColumnLayout {
    id: tools
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property string currentTool: stateModel.toolTab || "units"
    readonly property var tabs: [["units", "단위"], ["ratio", "비율"], ["color", "색상"],
        ["date", "날짜"], ["text", "글자"], ["world", "세계"], ["split", "정산"],
        ["zones", "창 배치"], ["profiles", "작업 환경"], ["overview", "작업 공간"],
        ["window-search", "창 검색"], ["navigator", "통합 탐색"], ["palette", "통합 검색"],
        ["random", "뽑기"]]
    property int routeSerial: 0
    property var profileIntent: null
    property var overviewIntent: null
    property var searchIntent: null
    function openRoute(route) {
        if (!route) return;
        if (route.kind === "profile" && Profiles.validName(route.name)) {
            profileIntent = {serial: ++routeSerial, name: route.name};
            stateModel.toolTab = "profiles";
        } else if (route.kind === "workspace" && Number.isInteger(route.workspace)
                   && route.workspace >= 1 && route.workspace <= 9) {
            overviewIntent = {serial: ++routeSerial, workspace: route.workspace};
            stateModel.toolTab = "overview";
        } else if (route.kind === "search" && Palette.validQuery(route.query)) {
            searchIntent = {serial: ++routeSerial, query: route.query};
            stateModel.toolTab = "window-search";
        } else if (route.kind === "tool" && tabs.some(row => row[0] === route.tab)) {
            stateModel.toolTab = route.tab;
        }
    }
    readonly property int currentIndex: Math.max(0, tabs.findIndex(row => row[0] === currentTool))
    property string copyMessage: ""
    implicitHeight: 620
    spacing: 12
    function copy(text) {
        if (!text) return;
        Quickshell.clipboardText = text;
        copyMessage = "복사함 · " + (text.length > 40 ? text.slice(0, 39) + "…" : text);
        copied.restart();
    }
    onCurrentToolChanged: {
        copyMessage = "";
    }
    Timer { id: copied; interval: 1800; onTriggered: tools.copyMessage = "" }
    ToolTip.visible: tools.height < 220 && tools.copyMessage !== ""
    ToolTip.text: tools.copyMessage
    // Measure the actual tab font before dividing spare width. Keep each
    // name intact and scroll only when the sum of intrinsic widths requires it.
    Flickable {
        id: tabStrip
        objectName: "toolTabStrip"
        FontMetrics {
            id: tabMetrics
            font.family: tools.theme.fontFamily
            font.pixelSize: tools.theme.typeScale.control
            font.weight: Font.DemiBold
            font.variableAxes: tools.theme.fontAxes(Font.DemiBold)
        }
        function tabWidths(measured, available, spacing) {
            const minimum = measured.map(w => Math.max(56, Math.ceil(Number.isFinite(w) ? Math.max(0, w) : 0) + 28));
            const gap = Number.isFinite(spacing) ? Math.max(0, spacing) : 0;
            const total = minimum.reduce((sum, w) => sum + w, 0) + Math.max(0, minimum.length - 1) * gap;
            const spare = minimum.length && Number.isFinite(available) ? Math.max(0, available - total) / minimum.length : 0;
            return minimum.map(w => w + spare);
        }
        readonly property var widths: {
            // Explicit font dependency keeps the measured widths live.
            const currentFont = tabMetrics.font;
            const measured = tools.tabs.map(tab => tabMetrics.advanceWidth(tab[1]));
            return tabWidths(measured, width, tabRow.spacing);
        }
        readonly property bool mirroredTabs: tabRow.effectiveLayoutDirection === Qt.RightToLeft
        function nextIndex(index, direction, count, mirrored) {
            if (!Number.isInteger(count) || count <= 0 || !Number.isInteger(index)
                    || index < 0 || index >= count || (direction !== -1 && direction !== 1)) return -1;
            return (index + (mirrored ? -direction : direction) + count) % count;
        }
        function revealPosition(position, origin, extent, viewport, left, itemWidth) {
            const safe = v => Number.isFinite(v) ? Math.max(0, v) : 0;
            const low = Number.isFinite(origin) ? origin : 0;
            const width = safe(viewport), high = low + Math.max(0, safe(extent) - width);
            let next = Number.isFinite(position) ? position : low;
            if (width > 0 && Number.isFinite(left) && safe(itemWidth) > 0) {
                const right = left + itemWidth;
                if (itemWidth > width) next = left;
                else if (left < next) next = left - Math.min(8, Math.max(0, width - itemWidth));
                else if (right > next + width) next = right - width + Math.min(8, Math.max(0, width - itemWidth));
            }
            return Math.max(low, Math.min(high, next));
        }
        Layout.fillWidth: true
        implicitHeight: tabRow.implicitHeight
        contentWidth: tabRow.width
        contentHeight: height
        clip: true
        interactive: contentWidth > width + 0.5
        flickableDirection: Flickable.HorizontalFlick
        boundsBehavior: Flickable.StopAtBounds
        function reveal(item) {
            if (!item || width <= 0) return;
            const left = item.mapToItem(contentItem, 0, 0).x;
            const next = revealPosition(contentX, originX, contentWidth, width, left, item.width);
            if (Math.abs(next - contentX) > 0.01) {
                cancelFlick();
                contentX = next;
            }
        }
        function revealCurrent() { reveal(tabButtons.itemAt(tools.currentIndex)); }
        onWidthChanged: revealCurrent()
        ScrollIndicator.horizontal: ScrollIndicator {}
        Row {
            id: tabRow
            spacing: 4
            // Tab positions settle after a resize; reveal once they have.
            onPositioningComplete: tabStrip.revealCurrent()
            Repeater {
                id: tabButtons
                model: tools.tabs
                TouchButton {
                    id: tab
                    required property var modelData
                    required property int index
                    objectName: "toolTab_" + modelData[0]
                    theme: tools.theme
                    text: modelData[1]
                    label: modelData[1] + " 도구"
                    accent: tools.currentIndex === index
                    width: tabStrip.widths[index] ?? 56
                    baseHeight: Math.max(50, Math.ceil(tabMetrics.height) + 16)
                    onAccentChanged: if (accent) tabStrip.revealCurrent()
                    onActiveFocusChanged: if (activeFocus) tabStrip.reveal(tab)
                    activeFocusOnTab: accent || activeFocus
                    Accessible.role: Accessible.PageTab
                    Accessible.selected: accent
                    function choose(next) {
                        if (next < 0 || next >= tools.tabs.length) return;
                        tools.stateModel.toolTab = tools.tabs[next][0];
                        tabButtons.itemAt(next).forceActiveFocus(Qt.TabFocusReason);
                    }
                    Keys.onLeftPressed: choose(tabStrip.nextIndex(index, -1, tools.tabs.length, tabStrip.mirroredTabs))
                    Keys.onRightPressed: choose(tabStrip.nextIndex(index, 1, tools.tabs.length, tabStrip.mirroredTabs))
                    Keys.onPressed: event => {
                        if (event.key === Qt.Key_Home || event.key === Qt.Key_End) {
                            choose(event.key === Qt.Key_Home ? 0 : tools.tabs.length - 1);
                            event.accepted = true;
                        }
                    }
                    onClicked: tools.stateModel.toolTab = modelData[0]
                }
            }
        }
    }
    MotionStyle { id: tabMotion; theme: tools.theme; channel: "controls" }
    // Keep each form alive and retarget its current painted pose on reversal.
    component ToolPane: Item {
        id: pane
        required property int index
        required property Component form
        readonly property bool selected: tools.currentIndex === index
        readonly property alias transition: entry
        objectName: "toolsPane_" + tools.tabs[index][0]
        anchors.fill: parent
        visible: selected || entry.running
        enabled: selected
        z: selected ? 1 : 0
        opacity: entry.fadeAmount
        transformOrigin: Item.Top
        scale: tabMotion.spatial ? entry.poseScale : 1
        transform: Translate { y: tabMotion.spatial ? entry.poseY : 0 }
        Loader { anchors.fill: parent; sourceComponent: pane.form }
        MotionTransition {
            id: entry
            style: tabMotion
            shown: pane.selected
            animateOnCompleted: false
            entryScale: tabMotion.spatial ? 0.96 : 1
            entryX: 0
            entryY: Math.min(10, tabMotion.travel)
            exitX: 0
            exitY: entryY
            exitScale: entryScale
        }
    }
    Item {
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        ToolPane {
            index: 0
            form: Component { UnitTool { theme: tools.theme; onCopyRequested: text => tools.copy(text) } }
        }
        ToolPane {
            index: 1
            form: Component { RatioTool { theme: tools.theme; onCopyRequested: text => tools.copy(text) } }
        }
        ToolPane {
            index: 2
            form: Component { ColorTool { theme: tools.theme; onCopyRequested: text => tools.copy(text) } }
        }
        ToolPane {
            index: 3
            form: Component { DateCalculator { theme: tools.theme; today: tools.stateModel.clock.date; onCopyRequested: text => tools.copy(text) } }
        }
        ToolPane {
            index: 4
            form: Component { TextCountTool { theme: tools.theme; onCopyRequested: text => tools.copy(text) } }
        }
        ToolPane {
            index: 5
            form: Component { WorldClockTool { theme: tools.theme; now: tools.stateModel.clock.date; onCopyRequested: text => tools.copy(text) } }
        }
        ToolPane {
            index: 6
            form: Component { SplitTool { theme: tools.theme; onCopyRequested: text => tools.copy(text) } }
        }
        ToolPane {
            index: 7
            form: Component { SnapZoneEditor { theme: tools.theme; active: tools.currentTool === "zones" } }
        }
        ToolPane {
            index: 8
            form: Component { GroupProfileTool {
                theme: tools.theme; active: tools.currentTool === "profiles"
                entryIntent: tools.profileIntent
                onCopyRequested: text => tools.copy(text)
            } }
        }
        ToolPane {
            index: 9
            form: Component { WorkspaceOverviewTool {
                theme: tools.theme; active: tools.currentTool === "overview"
                entryIntent: tools.overviewIntent
                onProfilesRequested: tools.openRoute({kind: "tool", tab: "profiles"})
                onProfileRequested: name => tools.openRoute({kind: "profile", name: name})
                onSearchRequested: tools.openRoute({kind: "search", query: ""})
                onNavigatorRequested: tools.openRoute({kind: "tool", tab: "navigator"})
                onPaletteRequested: tools.openRoute({kind: "tool", tab: "palette"})
            } }
        }
        ToolPane {
            index: 10
            form: Component { WindowSearchTool {
                theme: tools.theme; active: tools.currentTool === "window-search"
                entryIntent: tools.searchIntent
                onOverviewRequested: tools.openRoute({kind: "tool", tab: "overview"})
                onNavigatorRequested: tools.openRoute({kind: "tool", tab: "navigator"})
                onPaletteRequested: tools.openRoute({kind: "tool", tab: "palette"})
            } }
        }
        ToolPane {
            index: 11
            form: Component { DesktopNavigatorTool {
                theme: tools.theme; active: tools.currentTool === "navigator"
                onProfileRequested: name => tools.openRoute({kind: "profile", name: name})
                onWindowSearchRequested: query => tools.openRoute({kind: "search", query: query})
                onToolRequested: name => tools.openRoute({kind: "tool", tab: name})
            } }
        }
        ToolPane {
            index: 12
            form: Component { DesktopPaletteTool {
                theme: tools.theme; active: tools.currentTool === "palette"
                onRouteRequested: route => tools.openRoute(route)
            } }
        }
        ToolPane {
            index: 13
            form: Component { RandomTool { theme: tools.theme; onCopyRequested: text => tools.copy(text) } }
        }
    }
    ToolLabel {
        objectName: "toolsCopyMessage"
        theme: tools.theme
        visible: tools.height >= 220
        text: tools.copyMessage
        elide: Text.ElideRight
        maximumLineCount: 1
        Accessible.role: Accessible.AlertMessage
    }
}
