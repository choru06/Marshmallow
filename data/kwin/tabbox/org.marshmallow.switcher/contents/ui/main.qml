// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtCore
import QtQuick
import QtQuick.Effects
import org.kde.kirigami as Kirigami
import org.kde.kwin as KWin
import org.kde.plasma.core as PlasmaCore
import "switcher-motion.js" as Motion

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
            readonly property int gap: 12
            readonly property int cardInset: 8
            readonly property int screenWidth: switcher.screenGeometry.width
            readonly property int screenHeight: switcher.screenGeometry.height
            readonly property int inset: screenWidth >= 480 ? 16 : 8
            readonly property int shadowRoom: Math.min(20, Math.floor(Math.min(screenWidth, screenHeight) / 20))
            readonly property int margins: 2 * (shadowRoom + inset)
            readonly property int availableWidth: Math.max(1, Math.min(1160, screenWidth - 2 * inset) - margins)
            readonly property int minCellWidth: Math.max(186, bodySize * 8)
            readonly property int maxColumns: Math.max(1, Math.min(screenHeight > screenWidth ? 2 : 4,
                                                                 Math.floor(availableWidth / minCellWidth)))
            readonly property int rows: Math.max(1, Math.ceil(grid.count / maxColumns))
            readonly property int columns: Math.max(1, Math.ceil(grid.count / rows))
            readonly property int cellWidth: Math.max(1, Math.min(268, Math.floor(availableWidth / columns)))
            readonly property int footerHeight: Math.max(28, Math.ceil(metrics.height))
            readonly property int previewHeight: Math.max(48, Math.min(Math.round((cellWidth - gap - 2 * cardInset) * 9 / 16),
                                                                     Math.floor(screenHeight * 0.33)))
            readonly property int cellHeight: previewHeight + footerHeight + 2 * cardInset + 4 + gap
            readonly property bool showHeading: screenHeight >= 240 && width >= 225
            readonly property int headingSpace: showHeading ? Math.ceil(header.implicitHeight) + 8 : 0
            readonly property int gridHeight: Math.max(1, Math.min(rows * cellHeight, Math.floor(screenHeight * 0.76),
                                                                 screenHeight - 2 * inset - margins - headingSpace))
            width: cellWidth * columns + margins
            height: gridHeight + headingSpace + margins

            // The user's Marshmallow motion, mirrored by the shell (see
            // switcher-motion.js). Read again each time the switcher opens, so
            // a changed speed or reduced-motion setting applies on the next
            // Alt+Tab. KDE's short duration is used only without a mirror.
            Settings {
                id: marshmallowMotion
                location: StandardPaths.writableLocation(StandardPaths.GenericCacheLocation) + "/marshmallow-touch-motion.ini"
            }
            property var motion: Motion.profile(key => undefined, Kirigami.Units.shortDuration)
            function readMotion() {
                marshmallowMotion.sync();
                motion = Motion.profile(key => marshmallowMotion.value("Motion/" + key), Kirigami.Units.shortDuration);
            }
            readonly property int selectionDuration: motion.select
            // Geometry may overshoot with a spring recipe; the fade never does.
            property real entryPhase: 1
            property real shiftPhase: 1
            property real risePhase: 1
            property real fadePhase: 1
            opacity: Motion.fadeOpacity(motion, fadePhase)
            scale: Motion.entryScale(motion, entryPhase)
            transform: Translate {
                x: Motion.entryShiftX(surface.motion, surface.shiftPhase, surface.shadowRoom)
                y: Motion.entryShift(surface.motion, surface.risePhase, surface.shadowRoom)
            }
            function showMotion() {
                entryAnimation.stop();
                shiftAnimation.stop();
                riseAnimation.stop();
                fadeAnimation.stop();
                if (switcher.visible) readMotion();
                entryPhase = switcher.visible && motion.enter > 0 ? 0 : 1;
                shiftPhase = entryPhase;
                risePhase = entryPhase;
                fadePhase = switcher.visible && motion.fadeDuration > 0 ? 0 : 1;
                if (entryPhase < 1) { entryAnimation.start(); shiftAnimation.start(); riseAnimation.start(); }
                if (fadePhase < 1) fadeAnimation.start();
            }
            Component.onCompleted: showMotion()
            Connections {
                target: switcher
                function onVisibleChanged() { surface.showMotion(); }
            }
            NumberAnimation {
                id: entryAnimation
                target: surface
                property: "entryPhase"
                to: 1
                duration: surface.motion.enter
                easing.type: Easing.BezierSpline
                easing.bezierCurve: surface.motion.scaleCurve
            }
            NumberAnimation {
                id: shiftAnimation
                target: surface
                property: "shiftPhase"
                to: 1
                duration: surface.motion.enter
                easing.type: Easing.BezierSpline
                easing.bezierCurve: surface.motion.xCurve
            }
            NumberAnimation {
                id: riseAnimation
                target: surface
                property: "risePhase"
                to: 1
                duration: surface.motion.enter
                easing.type: Easing.BezierSpline
                easing.bezierCurve: surface.motion.yCurve
            }
            NumberAnimation {
                id: fadeAnimation
                target: surface
                property: "fadePhase"
                to: 1
                duration: surface.motion.fadeDuration
                easing.type: Easing.BezierSpline
                easing.bezierCurve: surface.motion.fadeCurve
            }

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
                if (index < 0 || index >= grid.count) return
                switcher.currentIndex = index
                // The settings preview exposes selection but has no activate() method.
                if (typeof switcher.model.activate === "function") switcher.model.activate(index)
            }

            Keys.onPressed: event => {
                if (grid.count === 0) return
                const at = switcher.currentIndex
                const direction = grid.effectiveLayoutDirection === Qt.RightToLeft ? -1 : 1
                switch (event.key) {
                case Qt.Key_Left:
                    switcher.currentIndex = (at - direction + grid.count) % grid.count
                    break
                case Qt.Key_Right:
                    switcher.currentIndex = (at + direction + grid.count) % grid.count
                    break
                case Qt.Key_Up:
                    if (at >= surface.columns) switcher.currentIndex = at - surface.columns
                    break
                case Qt.Key_Down:
                    if (Math.floor(at / surface.columns) + 1 < surface.rows)
                        switcher.currentIndex = Math.min(at + surface.columns, grid.count - 1)
                    break
                case Qt.Key_Home: switcher.currentIndex = 0; break
                case Qt.Key_End: switcher.currentIndex = grid.count - 1; break
                case Qt.Key_Return: case Qt.Key_Enter: case Qt.Key_Space:
                    surface.activate(at)
                    break
                default: return
                }
                event.accepted = true
            }

            component RaisedSurface: Kirigami.ShadowedRectangle {
                id: box
                required property real blurSize
                required property real drop
                required property real shadowAlpha
                radius: 16
                shadow.size: blurSize
                shadow.yOffset: drop
                shadow.color: Qt.rgba(0, 0, 0, shadowAlpha)
                // Kirigami omits its shader shadow on the software scene graph.
                Repeater {
                    model: box.softwareRendering ? 7 : 0
                    Rectangle {
                        required property int index
                        readonly property real spread: (6 - index) * box.blurSize / 7
                        z: -1
                        x: -spread
                        y: box.drop - spread
                        width: box.width + 2 * spread
                        height: box.height + 2 * spread
                        radius: box.radius + spread
                        color: "black"
                        opacity: (index + 1) * box.shadowAlpha / 28
                        Accessible.ignored: true
                    }
                }
            }

            RaisedSurface {
                id: panel
                anchors.fill: parent
                anchors.margins: surface.shadowRoom
                color: surface.Kirigami.Theme.backgroundColor
                blurSize: 14
                drop: 5
                shadowAlpha: 0.14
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
                    anchors.leftMargin: surface.gap / 2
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
                    visible: surface.showHeading && grid.count > 0
                    anchors.right: parent.right
                    anchors.rightMargin: surface.gap / 2
                    anchors.verticalCenter: header.verticalCenter
                    text: (switcher.currentIndex + 1) + " / " + grid.count
                    color: surface.Kirigami.Theme.textColor
                    font.family: surface.family
                    font.pixelSize: surface.bodySize
                    Accessible.ignored: true
                }

                GridView {
                    id: grid
                    width: inner.width
                    height: surface.gridHeight
                    y: surface.headingSpace
                    cellWidth: surface.cellWidth
                    cellHeight: surface.cellHeight
                    clip: true
                    focus: true
                    keyNavigationEnabled: false
                    flickableDirection: Flickable.VerticalFlick
                    boundsBehavior: Flickable.StopAtBounds
                    cacheBuffer: 0
                    model: switcher.model
                    currentIndex: switcher.currentIndex
                    highlightMoveDuration: 0
                    Accessible.role: Accessible.List
                    Accessible.name: surface.heading
                    onCurrentIndexChanged: {
                        if (currentIndex >= 0) positionViewAtIndex(currentIndex, GridView.Contain)
                    }

                    delegate: Item {
                        id: cell
                        required property int index
                        required property var model
                        readonly property bool selected: GridView.isCurrentItem
                        readonly property bool inViewport: y < grid.contentY + grid.height && y + height > grid.contentY
                        readonly property bool canAnimateSelection: switcher.visible && inViewport && !grid.moving && surface.selectionDuration > 0
                        property real selectionPhase: selected ? 1 : 0
                        property bool motionReady: false
                        function selectMotion() {
                            if (!motionReady) return;
                            selectionAnimation.stop();
                            const target = selected ? 1 : 0;
                            if (!canAnimateSelection) { selectionPhase = target; return; }
                            selectionAnimation.to = target;
                            selectionAnimation.start();
                        }
                        onSelectedChanged: selectMotion()
                        onCanAnimateSelectionChanged: if (!canAnimateSelection && motionReady) {
                            selectionAnimation.stop();
                            selectionPhase = selected ? 1 : 0;
                        }
                        Component.onCompleted: {
                            selectionPhase = selected ? 1 : 0;
                            motionReady = true;
                        }
                        NumberAnimation {
                            id: selectionAnimation
                            target: cell
                            property: "selectionPhase"
                            duration: surface.selectionDuration
                            easing.type: Easing.BezierSpline
                            easing.bezierCurve: surface.motion.selectCurve
                        }
                        readonly property string title: model.caption || (surface.korean ? "제목 없는 창" : "Untitled window")
                        readonly property string contextText: [
                            model.minimized ? (surface.korean ? "최소화됨" : "Minimized") : "",
                            switcher.allDesktops ? model.desktopName : ""
                        ].filter(Boolean).join(" · ")
                        readonly property color ink: selected ? surface.Kirigami.Theme.highlightedTextColor : Kirigami.Theme.textColor
                        readonly property int lastRowCount: grid.count % surface.columns
                        readonly property real lastRowOffset: lastRowCount > 0 && index >= grid.count - lastRowCount
                                                             ? (surface.columns - lastRowCount) * width / 2 : 0
                        width: grid.cellWidth
                        height: grid.cellHeight
                        transform: Translate {
                            x: grid.effectiveLayoutDirection === Qt.RightToLeft ? -cell.lastRowOffset : cell.lastRowOffset
                        }
                        focus: selected
                        Kirigami.Theme.inherit: false
                        Kirigami.Theme.colorSet: Kirigami.Theme.View
                        Accessible.role: Accessible.ListItem
                        Accessible.name: title
                        Accessible.description: contextText
                        Accessible.focusable: true
                        Accessible.selectable: true
                        Accessible.selected: selected
                        Accessible.onPressAction: surface.activate(index)

                        RaisedSurface {
                            id: card
                            anchors.fill: parent
                            anchors.margins: surface.gap / 2
                            color: cell.selected ? surface.Kirigami.Theme.highlightColor : cell.Kirigami.Theme.backgroundColor
                            blurSize: 5
                            drop: 2
                            shadowAlpha: cell.selected ? 0.12 : 0.08
                            border.width: cell.selected ? 2 : 1
                            border.color: cell.selected ? cell.ink : Qt.alpha(cell.ink, 0.16)

                            Rectangle {
                                id: preview
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: surface.cardInset
                                height: surface.previewHeight
                                radius: Math.max(0, card.radius - surface.cardInset)
                                color: Qt.tint(cell.Kirigami.Theme.backgroundColor, Qt.alpha(cell.Kirigami.Theme.textColor, 0.05))
                                Accessible.ignored: true
                                // Only the thumbnail paint scales. The grid
                                // cell, tap target, keyboard focus and selected
                                // accessible state remain at the final geometry.
                                scale: surface.motion.spatial ? Motion.thumbnailScale(cell.selectionPhase) : 1

                                // Empty native frames and software rendering retain the window's own app icon.
                                Kirigami.Icon {
                                    anchors.centerIn: parent
                                    width: Math.min(56, parent.width, Math.floor(parent.height * 0.64))
                                    height: width
                                    source: cell.model.icon
                                    fallback: "application-x-executable"
                                }
                                Loader {
                                    anchors.fill: parent
                                    active: switcher.visible && preview.GraphicsInfo.api !== GraphicsInfo.Software
                                            && cell.inViewport
                                    sourceComponent: Item {
                                        // WindowThumbnail fits the whole window, keeping its aspect ratio.
                                        KWin.WindowThumbnail {
                                            anchors.fill: parent
                                            wId: cell.model.windowId
                                        }
                                        layer.enabled: true
                                        layer.effect: MultiEffect {
                                            maskEnabled: true
                                            maskSource: roundedMask
                                        }
                                        Rectangle {
                                            id: roundedMask
                                            anchors.fill: parent
                                            radius: preview.radius
                                            visible: false
                                            layer.enabled: true
                                        }
                                    }
                                }
                            }

                            Item {
                                anchors.left: preview.left
                                anchors.right: preview.right
                                anchors.top: preview.bottom
                                anchors.topMargin: 4
                                height: surface.footerHeight

                                Kirigami.Icon {
                                    id: appIcon
                                    anchors.left: parent.left
                                    anchors.leftMargin: 4
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 24
                                    height: width
                                    source: cell.model.icon
                                    fallback: "application-x-executable"
                                    Accessible.ignored: true
                                }
                                Text {
                                    anchors.left: appIcon.right
                                    anchors.leftMargin: 8
                                    anchors.right: marker.left
                                    anchors.rightMargin: 8
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: cell.title
                                    textFormat: Text.PlainText
                                    font.family: surface.family
                                    font.pixelSize: surface.bodySize
                                    color: cell.ink
                                    elide: Text.ElideRight
                                    Accessible.ignored: true
                                }
                                Rectangle {
                                    id: marker
                                    visible: cell.selected
                                    scale: surface.motion.spatial ? Motion.markerScale(cell.selectionPhase) : 1
                                    anchors.right: parent.right
                                    anchors.rightMargin: 4
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 8
                                    height: width
                                    radius: width / 2
                                    color: cell.ink
                                }
                            }
                            TapHandler { onTapped: surface.activate(cell.index) }
                        }
                    }
                }
                Text {
                    visible: grid.count === 0
                    anchors.centerIn: grid
                    width: grid.width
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
