// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ComboBox {
    id: choice
    required property var theme
    property string label: ""
    Layout.fillWidth: true
    implicitHeight: 52
    implicitWidth: 160
    leftPadding: 14
    rightPadding: 36
    textRole: "label"
    valueRole: "id"
    Accessible.name: label
    contentItem: Text {
        text: choice.displayText
        textFormat: Text.PlainText
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
        color: choice.theme.ink
        font.family: choice.theme.fontFamily
        font.variableAxes: choice.theme.fontAxes(Font.Normal)
        font.pixelSize: choice.theme.typeScale.control
    }
    indicator: Text {
        x: choice.width - width - 14
        anchors.verticalCenter: parent.verticalCenter
        text: "⌄"
        color: choice.theme.berry
        font.family: choice.theme.fontFamily
        font.pixelSize: 22
        Accessible.ignored: true
    }
    background: Rectangle {
        radius: 14
        color: choice.down ? choice.theme.pressed : choice.theme.card
        border.color: choice.activeFocus ? choice.theme.berry : choice.theme.stroke
        border.width: choice.activeFocus ? 2 : 1
    }
    delegate: ItemDelegate {
        id: option
        required property var modelData
        required property int index
        width: choice.width
        height: 52
        highlighted: choice.highlightedIndex === index
        contentItem: Text {
            text: option.modelData.label
            textFormat: Text.PlainText
            color: choice.theme.ink
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            font.family: choice.theme.fontFamily
            font.variableAxes: choice.theme.fontAxes(Font.Normal)
            font.pixelSize: choice.theme.typeScale.control
        }
        background: Rectangle { color: option.highlighted ? choice.theme.tint : choice.theme.paper }
    }
    popup: Popup {
        y: choice.height + 4
        width: choice.width
        padding: 4
        implicitHeight: Math.min(contentItem.implicitHeight + 8, 280,
                                 choice.Window.window ? Math.max(52, choice.Window.window.height - 16) : 280)
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: choice.popup.visible ? choice.delegateModel : null
            currentIndex: choice.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
            ScrollIndicator.vertical: ScrollIndicator {}
        }
        background: Rectangle { radius: 14; color: choice.theme.paper; border.color: choice.theme.stroke }
    }
}
