pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell.Services.Notifications
import "icons/Fluent.js" as Fluent

// One notification, as a popup or as a row in the list.
MaterialSurface {
    id: card
    surfaceRole: "panel"
    required property var center
    required property var note
    property bool floating: false
    // Shown after the app name in the list, such as "3분 전".
    property string when: ""
    signal closeRequested()
    signal activated()

    readonly property string icon: center.iconFor(note)
    readonly property bool critical: note.urgency === NotificationUrgency.Critical
    implicitHeight: content.implicitHeight + 28
    radius: typeof theme.surfaceRoundness === "number" ? theme.surfaceRoundness : 20
    color: floating ? theme.paper : theme.card

    Loader {
        anchors.fill: parent
        active: card.floating
        z: -1
        sourceComponent: SurfaceShadow { theme: card.theme; dark: card.theme.isDark === true; cornerRadius: card.radius }
    }
    // A critical notification carries the accent on its edge instead of a louder surface.
    Rectangle {
        objectName: "criticalNotificationStripe"
        visible: card.critical
        x: 0
        anchors.verticalCenter: parent.verticalCenter
        width: 4
        height: Math.max(12, parent.height - 2 * Math.min(card.radius, parent.height / 2 - 6))
        radius: 2
        color: card.theme.berry
    }
    MouseArea {
        anchors.fill: parent
        onClicked: {
            const main = card.note.actions.find(action => action.identifier === "default");
            if (main) main.invoke();
            card.activated();
        }
    }
    ColumnLayout {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 14
        anchors.leftMargin: 16
        anchors.rightMargin: 8
        spacing: 10
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Rectangle {
                Layout.alignment: Qt.AlignTop
                Layout.preferredWidth: 40
                Layout.preferredHeight: 40
                radius: 12
                color: card.theme.tint
                Image {
                    id: picture
                    anchors.fill: parent
                    anchors.margins: card.note.image ? 0 : 6
                    visible: status === Image.Ready
                    source: card.icon
                    sourceSize: Qt.size(64, 64)
                    fillMode: Image.PreserveAspectCrop
                }
                ShellGlyph {
                    anchors.centerIn: parent
                    width: 20
                    height: 20
                    visible: !picture.visible
                    theme: card.theme
                    tone: card.theme.berry
                    source: Fluent.urlFor("notifications")
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: [card.note.appName || "", card.when].filter(Boolean).join(" · ")
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: card.theme.fontFamily
                    font.variableAxes: card.theme.fontAxes(Font.Normal)
                    font.pixelSize: card.theme.typeScale.caption
                    color: card.theme.secondary
                }
                Text {
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: card.center.clean(card.note.summary)
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    font.family: card.theme.fontFamily
                    font.variableAxes: card.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: card.theme.typeScale.control
                    color: card.theme.ink
                }
                Text {
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: card.center.clean(card.note.body)
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    maximumLineCount: card.floating ? 3 : 6
                    elide: Text.ElideRight
                    font.family: card.theme.fontFamily
                    font.variableAxes: card.theme.fontAxes(Font.Normal)
                    font.pixelSize: card.theme.typeScale.caption + 1
                    color: card.theme.ink
                }
            }
            TouchButton {
                theme: card.theme
                Layout.alignment: Qt.AlignTop
                Layout.preferredWidth: 44
                Layout.preferredHeight: 44
                Layout.topMargin: -6
                curve: 22
                plain: true
                iconSize: 16
                symbol: "window-close"
                label: "알림 지우기"
                onClicked: card.closeRequested()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.rightMargin: 8
            visible: actions.count > 0
            spacing: 8
            Repeater {
                id: actions
                model: card.note.actions.filter(action => action.identifier !== "default" && action.text)
                TouchButton {
                    required property var modelData
                    theme: card.theme
                    Layout.fillWidth: true
                    // On a popup's paper the buttons take the card tone, in the list the paper tone.
                    filled: card.floating
                    baseHeight: 44
                    text: modelData.text
                    onClicked: {
                        modelData.invoke();
                        card.activated();
                    }
                }
            }
        }
    }
}
