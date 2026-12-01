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
    property bool raised: false
    // Plain buttons have no resting surface, for text tabs and quiet actions.
    property bool plain: false
    property bool strong: false
    property int curve: theme.radius
    property int iconSize: 21
    property string label: text

    property int baseHeight: 50
    implicitHeight: Math.max(Design.touchTarget - 4, baseHeight)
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
        raised: control.raised
        baseColor: control.strong ? control.theme.berry : control.plain ? "transparent"
                 : control.filled ? control.theme.card : control.theme.paper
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
                tone: control.strong && !control.down && !control.visualFocus ? control.theme.paper : control.theme.ink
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
                color: control.strong && !control.down && !control.visualFocus ? control.theme.paper
                     : control.plain && !control.accent && !control.down && !control.visualFocus ? control.theme.secondary
                     : buttonSurface.foreground
            }
        }
    }
}
