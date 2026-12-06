pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "ShortcutCatalog.js" as Catalog

// The built-in keyboard controls, grouped by where they work. Read-only:
// every row can take keyboard focus so a screen reader can walk the list.
Item {
    id: guide
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property var groups: Catalog.visibleGroups({
        standalone: stateModel.standaloneMode !== false,
        profileShortcuts: stateModel.profileShortcuts === true,
        profileKeymap: stateModel.profileKeymap
    })
    implicitHeight: Math.min(560, column.implicitHeight)

    FocusScrollView {
        id: scroller
        objectName: "shortcutGuideScroll"
        anchors.fill: parent
        ColumnLayout {
            id: column
            width: scroller.availableWidth
            spacing: 8
            Repeater {
                model: guide.groups
                ColumnLayout {
                    id: section
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.bottomMargin: 8
                    spacing: 8
                    Text {
                        objectName: "shortcutGroupTitle_" + section.modelData.id
                        Layout.fillWidth: true
                        Layout.leftMargin: 4
                        text: section.modelData.title
                        color: guide.theme.ink
                        wrapMode: Text.Wrap
                        font.family: guide.theme.fontFamily
                        font.variableAxes: guide.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: guide.theme.typeScale.control
                        Accessible.role: Accessible.Heading
                        Accessible.name: text
                    }
                    Group {
                        objectName: "shortcutGroup_" + section.modelData.id
                        theme: guide.theme
                        Repeater {
                            model: section.modelData.entries
                            Item {
                                id: row
                                required property var modelData
                                required property int index
                                readonly property real inner: width - 32
                                // Natural width of the key caps on one line.
                                readonly property real keysNatural: {
                                    let total = 0;
                                    for (let i = 0; i < chords.count; i++) {
                                        const chord = chords.itemAt(i);
                                        if (chord) total += chord.implicitWidth + (i > 0 ? keys.spacing : 0);
                                    }
                                    return total;
                                }
                                // Narrow screens and large text put the keys under the action.
                                readonly property bool stacked: label.implicitWidth + 16 + keysNatural > inner
                                objectName: "shortcut_" + section.modelData.id + "_" + modelData.id
                                Layout.fillWidth: true
                                implicitHeight: Math.max(48, (stacked ? label.height + 8 + keys.height
                                                                      : Math.max(label.height, keys.height)) + 20)
                                activeFocusOnTab: true
                                Accessible.role: Accessible.StaticText
                                Accessible.name: Catalog.accessibleName(modelData)
                                Accessible.focusable: true

                                Rectangle {
                                    objectName: "shortcutFocusRing"
                                    anchors.fill: parent
                                    anchors.margins: 3
                                    radius: Math.max(0, Math.min(guide.theme.radius, height / 2) - 3)
                                    color: "transparent"
                                    border.width: 2
                                    border.color: guide.theme.berry
                                    visible: row.activeFocus
                                }
                                Rectangle {
                                    visible: row.index < section.modelData.entries.length - 1
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    anchors.leftMargin: 16
                                    anchors.rightMargin: 16
                                    height: 1
                                    color: guide.theme.tint
                                }
                                Text {
                                    id: label
                                    x: 16
                                    y: row.stacked ? 10 : (row.height - height) / 2
                                    width: row.stacked ? row.inner : Math.max(0, row.inner - keys.width - 16)
                                    text: row.modelData.label
                                    wrapMode: Text.Wrap
                                    color: guide.theme.ink
                                    font.family: guide.theme.fontFamily
                                    font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                    font.pixelSize: guide.theme.typeScale.control
                                    Accessible.ignored: true
                                }
                                Flow {
                                    id: keys
                                    objectName: "shortcutKeys"
                                    x: row.stacked ? 16 : 16 + row.inner - width
                                    y: row.stacked ? label.y + label.height + 8 : (row.height - height) / 2
                                    width: Math.min(row.inner, row.keysNatural)
                                    spacing: 6
                                    Accessible.ignored: true
                                    Repeater {
                                        id: chords
                                        model: row.modelData.keys
                                        Row {
                                            id: chord
                                            required property var modelData
                                            required property int index
                                            spacing: 4
                                            Text {
                                                visible: chord.index > 0
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: "또는"
                                                color: guide.theme.secondary
                                                font.family: guide.theme.fontFamily
                                                font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                                font.pixelSize: guide.theme.typeScale.caption
                                            }
                                            Repeater {
                                                model: chord.modelData
                                                Row {
                                                    id: cap
                                                    required property string modelData
                                                    required property int index
                                                    spacing: 4
                                                    Text {
                                                        visible: cap.index > 0
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        text: "+"
                                                        color: guide.theme.secondary
                                                        font.family: guide.theme.fontFamily
                                                        font.pixelSize: guide.theme.typeScale.caption
                                                    }
                                                    // A key cap: the stroke shows below the face like a key's edge.
                                                    Rectangle {
                                                        objectName: "shortcutKeyCap"
                                                        width: Math.max(height, capText.implicitWidth + 16)
                                                        height: capText.implicitHeight + 10
                                                        radius: 8
                                                        color: guide.theme.stroke
                                                        Rectangle {
                                                            anchors.fill: parent
                                                            anchors.bottomMargin: 2
                                                            radius: parent.radius
                                                            color: guide.theme.tint
                                                        }
                                                        Text {
                                                            id: capText
                                                            anchors.centerIn: parent
                                                            anchors.verticalCenterOffset: -1
                                                            text: cap.modelData
                                                            color: guide.theme.ink
                                                            font.family: guide.theme.fontFamily
                                                            font.variableAxes: guide.theme.fontAxes(Font.Bold)
                                                            font.weight: Font.Bold
                                                            font.pixelSize: guide.theme.typeScale.caption
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
