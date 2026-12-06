// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "design.js" as Design

ComboBox {
    id: choice
    required property var theme
    property string label: ""
    property real popupWidth: width
    property real popupMaximumHeight: 280
    Layout.fillWidth: true
    implicitHeight: Design.touchTarget + Design.spacing[0]
    implicitWidth: 160
    leftPadding: Design.spacing[2]
    rightPadding: Design.spacing[5] + Design.spacing[0]
    textRole: "label"
    valueRole: "id"
    Accessible.name: label
    MotionStyle {
        id: motion
        theme: choice.theme
        channel: "controls"
    }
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
        x: choice.width - width - Design.spacing[2]
        anchors.verticalCenter: parent.verticalCenter
        text: "⌄"
        color: choice.theme.berry
        font.family: choice.theme.fontFamily
        font.pixelSize: 22
        Accessible.ignored: true
    }
    background: Rectangle {
        radius: Math.max(0, Math.min(choice.theme.radius ?? Design.radius, width / 2, height / 2))
        color: choice.down ? choice.theme.pressed : choice.theme.card
        border.color: choice.activeFocus ? choice.theme.berry : choice.theme.stroke
        border.width: choice.activeFocus ? 2 : 1
        // Effects only: monotonic colour interpolation, no overshoot.
        Behavior on color {
            enabled: motion.enabled
            ColorAnimation { duration: motion.duration(choice.down ? "press" : "fade") }
        }
        Behavior on border.color {
            enabled: motion.enabled
            ColorAnimation { duration: motion.duration("fade") }
        }
    }
    delegate: ItemDelegate {
        id: option
        required property var modelData
        required property int index
        width: ListView.view ? ListView.view.width : choice.width
        height: Design.touchTarget + Design.spacing[0]
        highlighted: choice.highlightedIndex === index
        text: modelData.label
        Accessible.name: text
        Accessible.selected: choice.currentIndex === index
        contentItem: Text {
            text: option.text
            textFormat: Text.PlainText
            color: choice.theme.ink
            elide: Text.ElideRight
            rightPadding: Design.spacing[5]
            verticalAlignment: Text.AlignVCenter
            font.family: choice.theme.fontFamily
            font.variableAxes: choice.theme.fontAxes(Font.Normal)
            font.pixelSize: choice.theme.typeScale.control
        }
        Text {
            visible: choice.currentIndex === option.index
            anchors.right: parent.right
            anchors.rightMargin: Design.spacing[2]
            anchors.verticalCenter: parent.verticalCenter
            text: "✓"
            color: choice.theme.berry
            font.family: choice.theme.fontFamily
            font.pixelSize: choice.theme.typeScale.control
            Accessible.ignored: true
        }
        background: Rectangle {
            color: option.highlighted ? choice.theme.tint : choice.theme.paper
            Behavior on color {
                enabled: motion.enabled
                ColorAnimation { duration: motion.duration("fade") }
            }
        }
    }
    popup: Popup {
        y: choice.height + Design.spacing[0]
        x: Math.min(0, choice.width - width)
        width: choice.popupWidth
        padding: Design.spacing[0]
        implicitHeight: Math.min(contentItem.implicitHeight + 2 * padding, choice.popupMaximumHeight,
                                 choice.Window.window ? Math.max(choice.implicitHeight, choice.Window.window.height - Design.spacing[3]) : choice.popupMaximumHeight)
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: choice.popup.visible ? choice.delegateModel : null
            currentIndex: choice.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
            ScrollIndicator.vertical: ScrollIndicator {}
        }
        background: Rectangle {
            radius: Math.max(0, Math.min(choice.theme.radius ?? Design.radius, width / 2, height / 2))
            color: choice.theme.paper
            border.color: choice.theme.stroke
        }
    }
}
