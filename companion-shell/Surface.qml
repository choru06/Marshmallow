pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

FocusScope {
    id: view
    required property var stateModel
    readonly property var theme: stateModel.theme
    property real reveal: 1
    readonly property bool full: stateModel.displayedPage === "apps"
    readonly property bool quick: stateModel.displayedPage === "controls"
    readonly property real motionOffset: (1 - reveal) * theme.travel * (full ? 1.5 : 1)
                                        * Math.min(1, theme.motionStrength) * (quick ? -1 : 1)
    readonly property int inset: width < 560 ? 12 : 28
    readonly property rect panelBounds: Qt.rect(panel.x, panel.y, panel.width, panel.height)
    readonly property int panelRadius: full ? 0 : Math.min(theme.radius, panel.width / 2, panel.height / 2)
    readonly property int shadowPadding: panelShadow.item ? panelShadow.item.padding : 0
    readonly property bool operationBusy: !full && !quick && pageLoader.item ? pageLoader.item.operationBusy === true : false

    function closePage() {
        if (!operationBusy) stateModel.page = "";
    }
    focus: true
    Keys.onEscapePressed: closePage()
    Rectangle {
        anchors.fill: parent
        color: view.full ? view.theme.paper : "#4541373b"
        transform: Translate { y: view.full ? view.motionOffset : 0 }
        radius: view.theme.roundedEdges ? view.theme.edgeRadius : 0
        antialiasing: radius > 0
        MouseArea { anchors.fill: parent; onClicked: view.closePage() }
    }
    Rectangle {
        id: panel
        x: view.quick ? view.width - width - view.inset : Math.round((view.width - width) / 2)
        y: (view.full ? 0 : view.quick ? view.inset : view.height - height - view.inset)
           + view.motionOffset
        width: view.full ? Math.min(1180, view.width) : Math.min(view.quick ? 460 : 660, Math.max(1, view.width - 2 * view.inset))
        height: view.full ? view.height : Math.max(1, Math.min(view.height - 2 * view.inset, view.quick ? 770 : 580))
        radius: view.panelRadius
        antialiasing: radius > 0
        color: view.full ? "transparent" : view.stateModel.panelColor
        Loader {
            id: panelShadow
            anchors.fill: parent
            active: !view.full
            z: -1
            sourceComponent: SurfaceShadow { dark: view.theme.isDark; cornerRadius: view.panelRadius }
        }
        MouseArea { anchors.fill: parent }
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: view.full ? (view.width < 580 ? 18 : 42) : 22
            spacing: view.full ? 22 : 14
            RowLayout {
                spacing: 8
                Layout.fillWidth: true
                Text {
                    text: view.full ? "앱 보관함" : view.quick ? "제어 센터" : "열린 창"
                    color: view.theme.ink
                    font.family: view.theme.fontFamily
                    font.variableAxes: view.theme.fontAxes(Font.Bold)
                    font.pixelSize: view.full ? (view.width < 580 ? 34 : 44) : 29
                    font.weight: Font.Bold
                    Layout.fillWidth: true
                }
                TouchButton {
                    theme: view.theme
                    text: "닫기"
                    enabled: !view.operationBusy
                    onClicked: view.closePage()
                }
            }
            Loader {
                id: pageLoader
                Layout.fillWidth: true
                Layout.fillHeight: true
                sourceComponent: view.full ? appsPage : view.quick ? controlsPage : windowsPage
                Component { id: appsPage; Launcher { stateModel: view.stateModel } }
                Component { id: controlsPage; Controls { stateModel: view.stateModel } }
                Component { id: windowsPage; Windows { stateModel: view.stateModel } }
            }
            Text {
                Layout.fillWidth: true
                visible: text !== ""
                text: view.stateModel.actionMessage
                color: view.theme.berry
                font.family: view.theme.fontFamily
                font.variableAxes: view.theme.fontAxes(Font.Normal)
                wrapMode: Text.Wrap
            }
        }
    }
}
