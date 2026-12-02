import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent

// A row inside a Group: an action with a chevron, or a switch when `toggle` is set.
Button {
    id: row
    required property var theme
    property string symbol: ""
    property string note: ""
    property bool toggle: false
    property bool current: false
    property bool divider: true

    Layout.fillWidth: true
    implicitHeight: Math.max(56, labels.implicitHeight + 20)
    leftPadding: 16
    rightPadding: 14
    topPadding: 0
    bottomPadding: 0
    focusPolicy: Qt.StrongFocus
    opacity: enabled ? 1 : 0.48
    Accessible.name: text
    Accessible.description: note
    Accessible.role: toggle ? Accessible.CheckBox : Accessible.Button
    Accessible.checkable: toggle
    Accessible.checked: toggle && current
    Accessible.onToggleAction: if (row.toggle && row.enabled) row.click()

    background: Item {
        Rectangle {
            anchors.fill: parent
            anchors.margins: 4
            radius: 12
            border.width: row.visualFocus ? 2 : 0
            border.color: row.theme.berry
            color: row.visualFocus || row.down ? row.theme.pressed : row.hovered ? row.theme.hover
                 : Qt.rgba(row.theme.hover.r, row.theme.hover.g, row.theme.hover.b, 0)
            Behavior on color {
                enabled: row.theme.motionEnabled
                ColorAnimation { duration: row.theme.duration(row.down ? 60 : 160) }
            }
        }
        Rectangle {
            visible: row.divider
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            height: 1
            color: row.theme.tint
        }
    }
    contentItem: RowLayout {
        spacing: 14
        ShellGlyph {
            visible: row.symbol !== ""
            theme: row.theme
            tone: row.theme.berry
            source: row.symbol !== "" ? Fluent.urlFor(row.symbol) : ""
            Layout.preferredWidth: 22
            Layout.preferredHeight: 22
        }
        ColumnLayout {
            id: labels
            Layout.fillWidth: true
            spacing: 3
            Text {
                Layout.fillWidth: true
                text: row.text
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                font.family: row.theme.fontFamily
                font.variableAxes: row.theme.fontAxes(Font.Normal)
                font.pixelSize: row.theme.typeScale.body
                color: row.theme.ink
            }
            Text {
                Layout.fillWidth: true
                visible: row.toggle && row.note !== ""
                text: row.note
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                font.family: row.theme.fontFamily
                font.variableAxes: row.theme.fontAxes(Font.Normal)
                font.pixelSize: row.theme.typeScale.caption
                color: row.theme.secondary
            }
        }
        Text {
            visible: !row.toggle && row.note !== ""
            text: row.note
            textFormat: Text.PlainText
            elide: Text.ElideRight
            Layout.maximumWidth: row.width * 0.45
            font.family: row.theme.fontFamily
            font.variableAxes: row.theme.fontAxes(Font.Normal)
            font.pixelSize: row.theme.typeScale.caption + 1
            color: row.theme.secondary
        }
        ShellGlyph {
            visible: !row.toggle
            theme: row.theme
            tone: row.theme.secondary
            source: Fluent.urlFor("next")
            Layout.preferredWidth: 18
            Layout.preferredHeight: 18
        }
        Rectangle {
            visible: row.toggle
            objectName: row.objectName + "Track"
            Layout.preferredWidth: 52
            Layout.preferredHeight: 32
            radius: height / 2
            color: row.current ? row.theme.berry : row.theme.secondary
            Behavior on color {
                enabled: row.theme.motionEnabled
                ColorAnimation { duration: row.theme.duration(160) }
            }
            Rectangle {
                objectName: row.objectName + "Knob"
                y: 4
                x: row.current ? parent.width - width - 4 : 4
                width: 24
                height: 24
                radius: 12
                color: row.theme.paper
                Behavior on x {
                    enabled: row.theme.motionEnabled && row.theme.travel > 0
                    NumberAnimation {
                        duration: row.theme.duration(200)
                        easing.type: row.theme.travel > 0 ? Easing.OutBack : Easing.OutCubic
                        easing.overshoot: 1.4
                    }
                }
            }
        }
    }
}
