// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "app-icons" as Artwork

ColumnLayout {
    id: widget
    required property var theme
    property bool compact: false
    signal launchRequested(var entry, Item source)
    signal appsRequested()

    readonly property var entries: {
        const apps = [];
        const limit = compact ? 4 : 6;
        for (const id of theme.pinnedApps || []) {
            const entry = Artwork.AppIcons.exactEntries[id] || Artwork.AppIcons.entries[id.toLowerCase()];
            if (entry && !apps.some(app => app.id === entry.id)) apps.push(entry);
            if (apps.length === limit) break;
        }
        return apps;
    }

    GridLayout {
        visible: widget.entries.length > 0
        Layout.fillWidth: true
        columns: Math.max(1, Math.floor((widget.width + columnSpacing) / (48 + columnSpacing)))
        columnSpacing: 8
        rowSpacing: 8

        Repeater {
            model: widget.entries
            TouchButton {
                id: app
                required property var modelData
                objectName: "widgetApp-" + modelData.id
                theme: widget.theme
                implicitWidth: 48
                Layout.preferredWidth: 48
                baseHeight: 48
                label: modelData.name
                onClicked: widget.launchRequested(modelData, app)
                contentItem: Item {
                    transform: Translate { x: app.background.contentOffsetX; y: app.background.contentOffset }
                    ShellGlyph {
                        anchors.centerIn: parent
                        width: 28
                        height: 28
                        theme: widget.theme
                        monochrome: false
                        source: Artwork.AppIcons.source(app.modelData, "", "application-x-executable")
                    }
                }
                ToolTip {
                    visible: app.hovered || app.visualFocus
                    delay: 450
                    text: app.label
                    font.family: widget.theme.fontFamily
                    font.pixelSize: widget.theme.typeScale.caption
                }
            }
        }
    }
    TouchButton {
        objectName: "widgetShortcutsOpenApps"
        visible: widget.entries.length === 0
        theme: widget.theme
        Layout.fillWidth: true
        baseHeight: 48
        plain: true
        text: "앱을 고정해 보세요"
        onClicked: widget.appsRequested()
    }
}
