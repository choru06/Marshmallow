import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "design.js" as Design
import "icons/Fluent.js" as Fluent

Button {
    id: control
    required property var theme
    property string symbol: ""
    property bool accent: false
    property bool filled: true
    property int curve: theme.radius
    property int iconSize: 21
    property string label: text

    implicitHeight: Math.max(Design.touchTarget, 50)
    implicitWidth: Math.max(Design.touchTarget, contentRow.implicitWidth + 28)
    leftPadding: 10
    rightPadding: 10
    focusPolicy: Qt.StrongFocus
    Accessible.name: label
    opacity: enabled ? 1 : 0.48

    background: PressSurface {
        id: buttonSurface
        theme: control.theme
        pressed: control.down
        hovered: control.hovered
        selected: control.accent
        keyboardFocus: control.visualFocus
        filled: control.filled
        curve: control.curve
    }
    contentItem: Item {
        transform: Translate { x: buttonSurface.contentOffsetX; y: buttonSurface.contentOffset }
        RowLayout {
            id: contentRow
            anchors.centerIn: parent
            width: Math.min(parent.width, implicitWidth)
            spacing: 8
            ShellGlyph {
                theme: control.theme
                monochrome: !!Fluent.urlFor(control.symbol) || control.symbol === "notifications"
                visible: control.symbol !== ""
                source: visible ? (Fluent.urlFor(control.symbol) || Quickshell.iconPath(control.symbol, "application-x-executable")) : ""
                Layout.preferredWidth: control.iconSize
                Layout.preferredHeight: control.iconSize
            }
            Text {
                visible: control.text !== ""
                Layout.fillWidth: true
                text: control.text
                textFormat: Text.PlainText
                font.family: control.theme.fontFamily
                font.variableAxes: control.theme.fontAxes(Font.DemiBold)
                font.pixelSize: Design.typeScale.control
                font.weight: Font.DemiBold
                elide: Text.ElideRight
                color: buttonSurface.foreground
            }
        }
    }
}
