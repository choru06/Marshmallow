// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell

ColumnLayout {
    id: tools
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property string currentTool: stateModel.toolTab || "units"
    readonly property var tabs: [["units", "단위"], ["ratio", "비율"], ["color", "색상"], ["date", "날짜"], ["text", "글자"]]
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
    RowLayout {
        Layout.fillWidth: true
        // Five 48 px tabs still fit the narrowest 240 px panel by giving up the gap.
        spacing: Math.max(0, Math.min(4, (tools.width - tools.tabs.length * 48) / (tools.tabs.length - 1)))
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
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.minimumWidth: 48
                activeFocusOnTab: accent || activeFocus
                Accessible.role: Accessible.PageTab
                Accessible.selected: accent
                function choose(next) {
                    tools.stateModel.toolTab = tools.tabs[next][0];
                    tabButtons.itemAt(next).forceActiveFocus(Qt.TabFocusReason);
                }
                Keys.onLeftPressed: choose((index + tools.tabs.length - 1) % tools.tabs.length)
                Keys.onRightPressed: choose((index + 1) % tools.tabs.length)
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
        TextCountTool { theme: tools.theme; onCopyRequested: text => tools.copy(text) }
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
