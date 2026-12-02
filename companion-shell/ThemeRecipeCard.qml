pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Button {
    id: card
    required property var theme
    required property var recipe
    property bool chosen: false
    objectName: "themeRecipe_" + recipe.id
    implicitHeight: 210
    implicitWidth: 180
    padding: 10
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.RadioButton
    Accessible.name: recipe.name
    Accessible.description: recipe.note
    Accessible.checkable: true
    Accessible.checked: chosen
    background: Rectangle {
        radius: 22
        color: card.down ? card.theme.pressed : card.theme.card
        border.width: card.chosen || card.visualFocus ? 2 : 1
        border.color: card.chosen || card.visualFocus ? card.theme.berry : card.theme.stroke
    }
    contentItem: ColumnLayout {
        spacing: 6
        ThemePreview {
            theme: card.theme
            values: Object.assign({}, card.theme.editingOptions, card.recipe.settings)
            compact: true
            Layout.fillWidth: true
            Layout.preferredHeight: 116
        }
        Text {
            Layout.fillWidth: true
            text: card.recipe.name + (card.chosen ? " · 선택됨" : "")
            textFormat: Text.PlainText
            font.family: card.theme.fontFamily
            font.variableAxes: card.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: 14
            color: card.theme.ink
            elide: Text.ElideRight
        }
        Text {
            Layout.fillWidth: true
            Layout.fillHeight: true
            text: card.recipe.note
            textFormat: Text.PlainText
            font.family: card.theme.fontFamily
            font.pixelSize: 12
            color: card.theme.secondary
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
    }
}
