// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Effects
import org.kde.kirigami as Kirigami
import org.kde.kwin as KWin
import org.kde.plasma.core as PlasmaCore

KWin.TabBoxSwitcher {
    id: switcher

    PlasmaCore.Dialog {
        location: PlasmaCore.Types.Floating
        flags: Qt.ToolTip | Qt.X11BypassWindowManagerHint
        backgroundHints: PlasmaCore.Dialog.NoBackground
        visible: switcher.visible
        x: Math.round(switcher.screenGeometry.x + (switcher.screenGeometry.width - surface.width) / 2)
        y: Math.round(switcher.screenGeometry.y + (switcher.screenGeometry.height - surface.height) / 2)

        mainItem: FocusScope {
            id: surface
            focus: true
            Kirigami.Theme.inherit: false
            Kirigami.Theme.colorSet: Kirigami.Theme.Window
            LayoutMirroring.enabled: Qt.application.layoutDirection === Qt.RightToLeft
            LayoutMirroring.childrenInherit: true

            readonly property string language: Qt.uiLanguage || Qt.locale().uiLanguages[0] || Qt.locale().name
            readonly property bool korean: language.toLowerCase().startsWith("ko")
            readonly property string heading: korean ? "열린 창" : "Open windows"
            readonly property string family: rounded.status === FontLoader.Ready ? rounded.name : Kirigami.Theme.defaultFont.family
            readonly property int bodySize: Math.max(16, Kirigami.Theme.defaultFont.pixelSize,
                                                     Math.round(Kirigami.Theme.defaultFont.pointSize * 4 / 3))
            readonly property int radius: 16
            readonly property int shadowRoom: Math.min(20, Math.floor(Math.min(switcher.screenGeometry.width,
                                                                               switcher.screenGeometry.height) / 20))
            readonly property int inset: switcher.screenGeometry.width >= 400 ? 16 : 8
            readonly property bool split: switcher.screenGeometry.width >= 760
                                          && switcher.screenGeometry.width >= switcher.screenGeometry.height
                                          && switcher.screenGeometry.height >= 400 && entries.count > 0
            readonly property bool showHeading: switcher.screenGeometry.height >= 240 && width >= 245
            readonly property int headingSpace: showHeading ? Math.ceil(header.implicitHeight) + 12 : 0
            readonly property int rowHeight: Math.max(56, Math.ceil(2 * metrics.height + 14))
            readonly property int rowsHeight: Math.max(1, entries.count) * rowHeight + Math.max(0, entries.count - 1) * entries.spacing
            readonly property int contentHeight: Math.min(Math.max(split ? 196 : rowHeight, rowsHeight),
                                                         Math.max(rowHeight, Math.floor(switcher.screenGeometry.height * 0.70)))
            width: Math.max(1, Math.min(split ? 792 : 472, switcher.screenGeometry.width - 2 * inset))
            height: Math.max(1, Math.min(switcher.screenGeometry.height - 2 * inset,
                                        contentHeight + headingSpace + 2 * (shadowRoom + inset)))

            FontLoader {
                id: rounded
                source: "../fonts/NanumSquareRoundR.ttf"
            }
            FontMetrics {
                id: metrics
                font.family: surface.family
                font.pixelSize: surface.bodySize
            }

            function activate(index) {
                if (index < 0 || index >= entries.count) return
                switcher.currentIndex = index
                // The settings preview exposes the rows and selection only.
                if (typeof switcher.model.activate === "function") switcher.model.activate(index)
            }

            Keys.onPressed: event => {
                if (entries.count === 0) return
                const at = switcher.currentIndex
                switch (event.key) {
                case Qt.Key_Up: case Qt.Key_Left:
                    switcher.currentIndex = (at + entries.count - 1) % entries.count
                    break
                case Qt.Key_Down: case Qt.Key_Right:
                    switcher.currentIndex = (at + 1) % entries.count
                    break
                case Qt.Key_Home: switcher.currentIndex = 0; break
                case Qt.Key_End: switcher.currentIndex = entries.count - 1; break
                case Qt.Key_Return: case Qt.Key_Enter: case Qt.Key_Space:
                    surface.activate(at)
                    break
                default: return
                }
                event.accepted = true
            }

            // Kirigami's software renderer draws the panel without its shadow.
            Repeater {
                model: surface.GraphicsInfo.api === GraphicsInfo.Software ? 7 : 0
                Rectangle {
                    required property int index
                    readonly property int spread: (6 - index) * 2
                    x: panel.x - spread
                    y: panel.y + 5 - spread
                    width: panel.width + 2 * spread
                    height: panel.height + 2 * spread
                    radius: surface.radius + spread
                    color: "black"
                    opacity: (index + 1) * 0.005
                    Accessible.ignored: true
                }
            }

            Kirigami.ShadowedRectangle {
                id: panel
                anchors.fill: parent
                anchors.margins: surface.shadowRoom
                radius: surface.radius
                color: surface.Kirigami.Theme.backgroundColor
                shadow.size: 14
                shadow.yOffset: 5
                shadow.color: Qt.rgba(0, 0, 0, 0.14)
                border.width: 1
                border.color: Qt.alpha(surface.Kirigami.Theme.textColor, 0.20)
            }

            Item {
                id: inner
                anchors.fill: panel
                anchors.margins: surface.inset

                Text {
                    id: header
                    visible: surface.showHeading
                    anchors.left: parent.left
                    anchors.right: counter.left
                    anchors.rightMargin: 12
                    text: surface.heading
                    textFormat: Text.PlainText
                    color: surface.Kirigami.Theme.textColor
                    font.family: surface.family
                    font.pixelSize: Math.round(surface.bodySize * 1.375)
                    font.bold: true
                    elide: Text.ElideRight
                    Accessible.role: Accessible.Heading
                }
                Text {
                    id: counter
                    visible: surface.showHeading && entries.count > 0
                    anchors.right: parent.right
                    anchors.verticalCenter: header.verticalCenter
                    text: (switcher.currentIndex + 1) + " / " + entries.count
                    color: surface.Kirigami.Theme.textColor
                    font.family: surface.family
                    font.pixelSize: surface.bodySize
                    Accessible.ignored: true
                }

                ListView {
                    id: entries
                    anchors.left: parent.left
                    y: surface.headingSpace
                    width: surface.split ? Math.floor((inner.width - 16) * 0.51) : inner.width
                    height: Math.max(0, inner.height - y)
                    clip: true
                    focus: true
                    keyNavigationEnabled: false
                    boundsBehavior: Flickable.StopAtBounds
                    model: switcher.model
                    currentIndex: switcher.currentIndex
                    spacing: 4
                    highlightMoveDuration: 0
                    Accessible.role: Accessible.List
                    Accessible.name: surface.heading
                    onCurrentIndexChanged: {
                        if (currentIndex >= 0) positionViewAtIndex(currentIndex, ListView.Contain)
                    }

                    delegate: Rectangle {
                        id: row
                        required property int index
                        required property var model
                        readonly property bool selected: ListView.isCurrentItem
                        readonly property string title: model.caption || (surface.korean ? "제목 없는 창" : "Untitled window")
                        readonly property string contextText: [
                            model.minimized ? (surface.korean ? "최소화됨" : "Minimized") : "",
                            switcher.allDesktops ? model.desktopName : ""
                        ].filter(Boolean).join(" · ")
                        readonly property color ink: selected ? surface.Kirigami.Theme.highlightedTextColor : surface.Kirigami.Theme.textColor
                        width: entries.width
                        height: surface.rowHeight
                        radius: surface.radius
                        color: selected ? surface.Kirigami.Theme.highlightColor : "transparent"
                        border.width: selected ? 2 : 0
                        border.color: ink
                        focus: selected
                        Accessible.role: Accessible.ListItem
                        Accessible.name: title
                        Accessible.description: contextText
                        Accessible.focusable: true
                        Accessible.selectable: true
                        Accessible.selected: selected
                        Accessible.onPressAction: surface.activate(index)

                        Kirigami.Icon {
                            id: appIcon
                            anchors.left: parent.left
                            anchors.leftMargin: 12
                            anchors.verticalCenter: parent.verticalCenter
                            width: 32
                            height: width
                            source: row.model.icon
                            fallback: "application-x-executable"
                            Accessible.ignored: true
                        }
                        Column {
                            anchors.left: appIcon.right
                            anchors.leftMargin: 12
                            anchors.right: marker.left
                            anchors.rightMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            Text {
                                width: parent.width
                                text: row.title
                                textFormat: Text.PlainText
                                font.family: surface.family
                                font.pixelSize: surface.bodySize
                                color: row.ink
                                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                                maximumLineCount: row.contextText ? 1 : 2
                                elide: Text.ElideRight
                                Accessible.ignored: true
                            }
                            Text {
                                visible: row.contextText !== ""
                                width: parent.width
                                text: row.contextText
                                textFormat: Text.PlainText
                                font.family: surface.family
                                font.pixelSize: Math.round(surface.bodySize * 0.8125)
                                color: row.ink
                                elide: Text.ElideRight
                                Accessible.ignored: true
                            }
                        }
                        Rectangle {
                            id: marker
                            visible: row.selected
                            anchors.right: parent.right
                            anchors.rightMargin: 12
                            anchors.verticalCenter: parent.verticalCenter
                            width: 8
                            height: width
                            radius: width / 2
                            color: row.ink
                        }
                        TapHandler { onTapped: surface.activate(row.index) }
                    }
                }

                Rectangle {
                    id: preview
                    visible: surface.split
                    anchors.left: entries.right
                    anchors.leftMargin: 16
                    anchors.right: parent.right
                    y: entries.y
                    height: entries.height
                    radius: surface.radius
                    Kirigami.Theme.inherit: false
                    Kirigami.Theme.colorSet: Kirigami.Theme.View
                    color: Kirigami.Theme.backgroundColor
                    Accessible.ignored: true

                    // Keep an app icon in software rendering or whenever KWin has no live frame.
                    Kirigami.Icon {
                        anchors.centerIn: parent
                        width: Math.min(64, parent.width, parent.height)
                        height: width
                        source: entries.currentItem?.model.icon
                        fallback: "application-x-executable"
                    }
                    Loader {
                        anchors.fill: parent
                        active: preview.visible && switcher.visible && !!entries.currentItem
                                && GraphicsInfo.api !== GraphicsInfo.Software
                        sourceComponent: Item {
                            KWin.WindowThumbnail {
                                anchors.fill: parent
                                anchors.margins: 12
                                wId: entries.currentItem.model.windowId
                            }
                            layer.enabled: true
                            layer.effect: MultiEffect {
                                maskEnabled: true
                                maskSource: previewMask
                            }
                            Rectangle {
                                id: previewMask
                                anchors.fill: parent
                                radius: surface.radius
                                visible: false
                                layer.enabled: true
                            }
                        }
                    }
                }
                Text {
                    visible: entries.count === 0
                    anchors.centerIn: entries
                    width: entries.width
                    text: surface.korean ? "열린 창이 없습니다." : "No open windows."
                    textFormat: Text.PlainText
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    font.family: surface.family
                    font.pixelSize: surface.bodySize
                    color: surface.Kirigami.Theme.textColor
                }
            }
        }
    }
}
