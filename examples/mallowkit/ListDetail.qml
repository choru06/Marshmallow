// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "../../companion-shell/ThemeCatalog.js" as Catalog

StarterWindow {
    id: root
    property int selected: 0
    readonly property var current: walks.get(selected)
    title: qsTr("산책 수첩")
    width: pane.navigationWidth + pane.paneGap + readingWidth + 2 * gutter

    ListModel {
        id: walks
        ListElement {
            name: "노을 강변길"; distance: "3.2 km"; duration: "50분"
            gear: "물과 손전등"; packed: false; memo: ""
            stops: [
                ListElement { place: "나루터" },
                ListElement { place: "갈대밭" },
                ListElement { place: "노을 전망대" }
            ]
        }
        ListElement {
            name: "숲속 오솔길"; distance: "2.4 km"; duration: "40분"
            gear: "물과 돗자리"; packed: false; memo: ""
            stops: [
                ListElement { place: "숲 입구" },
                ListElement { place: "편백나무 쉼터" },
                ListElement { place: "작은 연못" }
            ]
        }
        ListElement {
            name: "성곽 산책길"; distance: "4.1 km"; duration: "1시간 20분"
            gear: "모자와 간식"; packed: false; memo: ""
            stops: [
                ListElement { place: "돌담길" },
                ListElement { place: "북문" },
                ListElement { place: "산마루 정자" }
            ]
        }
    }
    function back() {
        pane.detailSelected = false
        choices.itemAt(selected).forceActiveFocus(Qt.TabFocusReason)
    }
    Shortcut {
        sequence: "Escape"
        enabled: !(root.activeFocusItem as MallowField)?.inputMethodComposing
                 && (details.editing || (pane.compact && pane.detailShown))
        onActivated: details.editing ? details.escapeEdit() : root.back()
    }

    MallowAdaptivePane {
        id: pane
        theme: root.theme
        anchors.centerIn: parent
        width: Math.min(parent.width - 2 * root.gutter, navigationWidth + paneGap + root.readingWidth)
        height: parent.height - 2 * root.gutter
        paneGap: root.gutter
        navigationWidth: root.railWidth
        minimumNavigationWidth: navigationWidth
        minimumDetailWidth: root.minimumWidth - 2 * root.gutter
        breakpoint: minimumNavigationWidth + paneGap + minimumDetailWidth

        navigation: MallowCard {
            theme: root.theme
            anchors.fill: parent
            enabled: !details.editing
            StarterScroll {
                id: rail
                anchors.fill: parent
                anchors.margins: root.gutter
                ColumnLayout {
                    width: rail.availableWidth
                    spacing: root.theme.spacing[1]
                    MallowLabel {
                        theme: root.theme
                        text: root.title
                        heading: true
                        Layout.fillWidth: true
                    }
                    Repeater {
                        id: choices
                        model: walks
                        delegate: MallowButton {
                            id: choice
                            required property int index
                            required property string name
                            required property string duration
                            objectName: "walk-" + index
                            theme: root.theme
                            text: name
                            Accessible.description: duration
                            checked: root.selected === index
                            plain: true
                            Layout.fillWidth: true
                            contentItem: ColumnLayout {
                                spacing: root.theme.spacing[0]
                                MallowLabel {
                                    theme: root.theme
                                    text: choice.name
                                    color: choice.contentInk
                                    font.bold: choice.checked
                                    Layout.fillWidth: true
                                }
                                MallowLabel {
                                    theme: root.theme
                                    text: choice.duration
                                    color: choice.secondaryContentInk
                                    font.pixelSize: theme.caption
                                    Layout.fillWidth: true
                                }
                            }
                            onClicked: {
                                root.selected = index
                                pane.detailSelected = true
                                if (pane.compact) backButton.forceActiveFocus(Qt.TabFocusReason)
                            }
                        }
                    }
                }
            }
        }
        detail: ColumnLayout {
            anchors.fill: parent
            spacing: root.theme.spacing[1]
            MallowButton {
                id: backButton
                objectName: "backToWalks"
                theme: root.theme
                visible: pane.compact && !details.editing
                plain: true
                text: qsTr("‹ 산책 목록")
                onClicked: root.back()
            }
            EditableStack {
                id: details
                theme: root.theme
                title: root.current.name
                Layout.fillWidth: true
                Layout.fillHeight: true
                blocks: [
                    {id: "route", title: qsTr("걸을 길"), body: routeBlock},
                    {id: "packing", title: qsTr("준비물"), body: packingBlock},
                    {id: "note", title: qsTr("한 줄 메모"), body: noteBlock}
                ]
                // Keep the editor reachable when a side-by-side window narrows.
                onEditingChanged: if (editing) pane.detailSelected = true
            }
        }
    }

    Component {
        id: routeBlock
        ColumnLayout {
            spacing: root.theme.spacing[1]
            MallowLabel {
                theme: root.theme
                text: qsTr("%1 · %2").arg(root.current.distance).arg(root.current.duration)
                heading: true
                color: theme.accent
                Layout.fillWidth: true
            }
            Item {
                id: route
                readonly property real marker: root.theme.spacing[2]
                implicitHeight: labels.implicitHeight
                Layout.fillWidth: true
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: (route.marker - height) / 2
                    height: Catalog.controlStroke(root.theme.spacing, root.theme.highContrast)
                    width: stops.count > 1 ? route.width * (stops.count - 1) / stops.count : 0
                    color: root.theme.accent
                }
                RowLayout {
                    id: labels
                    width: route.width
                    spacing: 0
                    uniformCellSizes: true
                    Repeater {
                        id: stops
                        model: root.current.stops
                        delegate: MallowLabel {
                            required property string place
                            theme: root.theme
                            text: place
                            font.pixelSize: theme.caption
                            horizontalAlignment: Text.AlignHCenter
                            topPadding: route.marker + theme.spacing[1]
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignTop
                            Rectangle {
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: route.marker
                                height: width
                                radius: width / 2
                                color: root.theme.accent
                            }
                        }
                    }
                }
            }
        }
    }
    Component {
        id: packingBlock
        MallowSwitch {
            objectName: "packingCheck"
            theme: root.theme
            text: qsTr("%1 챙기기").arg(root.current.gear)
            checked: root.current.packed
            onToggled: walks.setProperty(root.selected, "packed", checked)
        }
    }
    Component {
        id: noteBlock
        MallowField {
            objectName: "walkNote"
            theme: root.theme
            placeholderText: qsTr("기억할 것을 적어 두세요")
            text: root.current.memo
            Accessible.name: qsTr("한 줄 메모")
            onTextEdited: walks.setProperty(root.selected, "memo", text)
        }
    }
}
