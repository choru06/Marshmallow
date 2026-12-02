pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

FocusScope {
    id: view
    required property var stateModel
    readonly property var theme: stateModel.theme
    property real reveal: 1
    readonly property string shown: stateModel.displayedPage
    readonly property bool full: shown === "apps"
    readonly property bool quick: shown === "controls" || shown === "appearance" || shown === "notifications" || shown === "memo" || shown === "tips"
    readonly property bool sub: wide || shown === "notifications" || shown === "memo" || shown === "tips"
    readonly property bool wide: shown === "appearance"
    readonly property real motionOffset: (1 - reveal) * theme.travel * (full ? 1.5 : 1)
                                        * Math.min(1, theme.motionStrength) * (quick ? -1 : 1)
    readonly property int inset: width < 560 ? 8 : 12
    readonly property int pad: full ? (width < 580 ? 16 : 40) : width < 560 ? 16 : 20
    readonly property rect panelBounds: Qt.rect(panel.x, panel.y, panel.width, panel.height)
    // A sheet holds 16–20px cards at a 20px inset, so its own corner is larger.
    readonly property int panelRadius: full ? 0 : Math.min(28, panel.width / 2, panel.height / 2)
    readonly property int shadowPadding: panelShadow.item ? panelShadow.item.padding : 0
    readonly property bool operationBusy: shown === "windows" && pageLoader.item ? pageLoader.item.operationBusy === true : false

    // True once the opening motion has finished, so later size changes can animate.
    property bool settled: false
    onRevealChanged: if (reveal >= 1) settled = true; else if (reveal <= 0) settled = false
    onShownChanged: if (settled) pageFade.restart()
    function closePage() {
        if (!operationBusy) stateModel.page = "";
    }
    focus: true
    Keys.onEscapePressed: closePage()
    Rectangle {
        anchors.fill: parent
        color: view.full ? view.theme.paper : "#3d493239"
        transform: Translate { y: view.full ? view.motionOffset : 0 }
        radius: view.theme.roundedEdges ? view.theme.edgeRadius : 0
        antialiasing: radius > 0
        MouseArea { anchors.fill: parent; onClicked: view.closePage() }
    }
    Rectangle {
        id: panel
        readonly property int available: Math.max(1, view.height - 2 * view.inset)
        x: view.quick ? view.width - width - view.inset : Math.round((view.width - width) / 2)
        y: (view.full ? 0 : view.quick ? view.inset : view.height - height - view.inset)
           + view.motionOffset
        width: view.full ? Math.min(1120, view.width)
             : Math.min(view.wide ? 780 : view.quick ? 400 : 760, Math.max(1, view.width - 2 * view.inset))
        // Sheets are as tall as their contents, up to the screen.
        height: view.full ? view.height
              : Math.min(available, layout.implicitHeight + 2 * view.pad)
        radius: view.panelRadius
        antialiasing: radius > 0
        color: view.full ? "transparent" : view.stateModel.panelColor
        // A sheet grows out of the edge it belongs to: the status chip or the dock.
        transformOrigin: view.quick ? Item.TopRight : Item.Bottom
        scale: view.full || view.theme.travel === 0 ? 1 : 0.94 + 0.06 * Math.min(1.04, view.reveal)
        // Moving between the control center and its settings resizes the same sheet.
        Behavior on width {
            enabled: view.settled && view.theme.motionEnabled && view.theme.travel > 0
            NumberAnimation { duration: view.theme.duration(260); easing.type: Easing.OutCubic }
        }
        Behavior on height {
            enabled: view.settled && view.theme.motionEnabled && view.theme.travel > 0
            NumberAnimation { duration: view.theme.duration(260); easing.type: Easing.OutCubic }
        }
        Loader {
            id: panelShadow
            anchors.fill: parent
            active: !view.full
            z: -1
            sourceComponent: SurfaceShadow { dark: view.theme.isDark; cornerRadius: view.panelRadius }
        }
        MouseArea { anchors.fill: parent }
        ColumnLayout {
            id: layout
            anchors.fill: parent
            anchors.margins: view.pad
            spacing: 16

            // The control center is titled by the time, the other sheets by their name.
            RowLayout {
                visible: !view.full
                spacing: 8
                Layout.fillWidth: true
                TouchButton {
                    visible: view.sub
                    theme: view.theme
                    Layout.preferredWidth: 48
                    Layout.leftMargin: -8
                    curve: 24
                    plain: true
                    symbol: "go-previous"
                    label: "제어 센터로 돌아가기"
                    onClicked: view.stateModel.openPage("controls")
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.leftMargin: view.sub ? 0 : 4
                    spacing: 6
                    Text {
                        Layout.fillWidth: true
                        text: view.shown === "controls" ? Qt.formatTime(view.stateModel.clock.date, "HH:mm")
                            : view.wide ? "모양과 움직임" : view.shown === "notifications" ? "알림" : view.shown === "memo" ? "메모" : view.shown === "tips" ? "쓰는 법" : "열린 창"
                        color: view.theme.ink
                        elide: Text.ElideRight
                        font.family: view.theme.fontFamily
                        font.variableAxes: view.theme.fontAxes(Font.Bold)
                        font.pixelSize: view.shown === "controls" ? 40 : 24
                        font.weight: Font.Bold
                        Accessible.role: Accessible.Heading
                    }
                    Button {
                        id: dateButton
                        visible: view.shown === "controls"
                        Layout.leftMargin: -10
                        Layout.topMargin: -6
                        leftPadding: 10
                        rightPadding: 10
                        implicitHeight: 48
                        focusPolicy: Qt.StrongFocus
                        text: Qt.locale("ko_KR").toString(view.stateModel.clock.date, "M월 d일 dddd")
                        Accessible.name: text + ", 달력 " + (view.stateModel.calendarOpen ? "접기" : "펼치기")
                        onClicked: view.stateModel.calendarOpen = !view.stateModel.calendarOpen
                        background: Rectangle {
                            radius: height / 2
                            border.width: dateButton.visualFocus ? 2 : 0
                            border.color: view.theme.berry
                            color: dateButton.down || dateButton.visualFocus ? view.theme.pressed
                                 : view.stateModel.calendarOpen ? view.theme.tint : dateButton.hovered ? view.theme.hover : "transparent"
                        }
                        contentItem: Text {
                            text: dateButton.text
                            verticalAlignment: Text.AlignVCenter
                            color: view.stateModel.calendarOpen ? view.theme.berry : view.theme.secondary
                            font.family: view.theme.fontFamily
                            font.variableAxes: view.theme.fontAxes(Font.Normal)
                            font.pixelSize: view.theme.typeScale.control
                        }
                    }
                }
                TouchButton {
                    theme: view.theme
                    Layout.preferredWidth: 48
                    Layout.alignment: Qt.AlignTop
                    curve: 24
                    symbol: "window-close"
                    label: "닫기"
                    enabled: !view.operationBusy
                    onClicked: view.closePage()
                }
            }
            Loader {
                id: pageLoader
                Layout.fillWidth: true
                Layout.fillHeight: true
                NumberAnimation {
                    id: pageFade
                    target: pageLoader
                    property: "opacity"
                    from: view.theme.fades ? 0 : 1
                    to: 1
                    duration: view.theme.duration(220)
                    easing.type: Easing.OutCubic
                }
                sourceComponent: view.full ? appsPage : view.shown === "controls" ? controlsPage
                               : view.wide ? appearancePage : view.shown === "notifications" ? notificationsPage
                               : view.shown === "memo" ? memoPage : view.shown === "tips" ? tipsPage : windowsPage
                Component { id: appsPage; Launcher { stateModel: view.stateModel } }
                Component { id: controlsPage; Controls { stateModel: view.stateModel } }
                Component { id: windowsPage; Windows { stateModel: view.stateModel } }
                Component { id: notificationsPage; Notifications { stateModel: view.stateModel } }
                Component { id: memoPage; Memo { stateModel: view.stateModel } }
                Component { id: tipsPage; Tips { stateModel: view.stateModel } }
                Component {
                    id: appearancePage
                    Item {
                        implicitHeight: appearance.implicitHeight
                        Flickable {
                            id: appearanceScroll
                            anchors.fill: parent
                            contentWidth: width
                            contentHeight: appearance.implicitHeight
                            clip: contentHeight > height
                            boundsBehavior: Flickable.StopAtBounds
                            flickableDirection: Flickable.VerticalFlick
                            ScrollIndicator.vertical: ScrollIndicator {}
                            Connections {
                                target: view.Window.window
                                function onActiveFocusItemChanged() {
                                    const focused = view.Window.window.activeFocusItem;
                                    if (!focused) return;
                                    let ancestor = focused.parent;
                                    while (ancestor && ancestor !== appearance) ancestor = ancestor.parent;
                                    if (!ancestor) return;
                                    const position = focused.mapToItem(appearance, 0, 0);
                                    if (position.y < appearanceScroll.contentY)
                                        appearanceScroll.contentY = Math.max(0, position.y - 8);
                                    else if (position.y + focused.height > appearanceScroll.contentY + appearanceScroll.height)
                                        appearanceScroll.contentY = Math.min(Math.max(0, appearanceScroll.contentHeight - appearanceScroll.height),
                                                                            position.y + focused.height - appearanceScroll.height + 8);
                                }
                            }
                            AppearanceSettings {
                                id: appearance
                                width: appearanceScroll.width
                                theme: view.theme
                                blurAvailable: view.stateModel.blurAvailable === true
                                onSwitchNotifier: toShell => {
                                    view.theme.setOption("shellNotifications", toShell);
                                    view.stateModel.runAction("notifier", toShell ? "shell" : "plasma");
                                }
                            }
                        }
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                visible: text !== "" && !view.full
                text: view.stateModel.actionMessage || view.theme.settingsMessage
                textFormat: Text.PlainText
                color: view.theme.berry
                font.family: view.theme.fontFamily
                font.variableAxes: view.theme.fontAxes(Font.Normal)
                font.pixelSize: view.theme.typeScale.control
                wrapMode: Text.Wrap
            }
        }
    }
}
