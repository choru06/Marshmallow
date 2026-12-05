pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Applying a recipe and keeping a favourite are independent keyboard targets.
Item {
    id: card
    required property var theme
    required property var recipe
    property bool chosen: false
    property bool favorite: false
    readonly property string previewAppearanceMode: theme.editingOptions.appearanceMode
    readonly property var previewValues: Object.assign({appearanceMode: previewAppearanceMode}, recipe.settings)
    signal clicked()
    signal favoriteRequested()
    implicitHeight: 180
    implicitWidth: 180

    Button {
        id: applyButton
        objectName: "themeRecipe_" + card.recipe.id
        readonly property bool chosen: card.chosen
        anchors.fill: parent
        padding: 10
        focusPolicy: Qt.StrongFocus
        Accessible.role: Accessible.RadioButton
        Accessible.name: card.recipe.name
        Accessible.description: card.recipe.note
        Accessible.checkable: true
        Accessible.checked: card.chosen
        onClicked: card.clicked()
        PointerPull { id: applyPull; objectName: "recipePointerPull"; control: applyButton; theme: card.theme; pressed: applyButton.down }
        background: Rectangle {
            transform: Translate { x: applyPull.offset.x; y: applyPull.offset.y }
            radius: Math.max(4, Math.min(card.theme.radius, 22))
            color: applyButton.down ? card.theme.pressed : applyButton.hovered ? card.theme.hover : card.theme.card
            border.width: card.chosen || applyButton.visualFocus ? 2 : 1
            border.color: card.chosen || applyButton.visualFocus ? card.theme.berry : card.theme.stroke
        }
        contentItem: ColumnLayout {
            transform: Translate { x: applyPull.offset.x; y: applyPull.offset.y }
            spacing: 6
            ThemePreview {
                theme: card.theme
                values: card.previewValues
                compact: true
                Layout.fillWidth: true
                Layout.preferredHeight: 116
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.rightMargin: 50
                spacing: 4
                Text {
                    Layout.fillWidth: true
                    text: card.recipe.name
                    textFormat: Text.PlainText
                    font.family: card.theme.fontFamily
                    font.variableAxes: card.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: 14
                    color: card.theme.ink
                    elide: Text.ElideRight
                    Layout.fillHeight: true
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }
    }
    Button {
        id: favoriteButton
        objectName: "favoriteTheme_" + card.recipe.id
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 8
        anchors.bottomMargin: 4
        width: 48
        height: 48
        padding: 0
        focusPolicy: Qt.StrongFocus
        Accessible.role: Accessible.CheckBox
        Accessible.name: card.recipe.name + (card.favorite ? " 즐겨찾기에서 빼기" : " 즐겨찾기에 담기")
        Accessible.description: "즐겨찾기만 바꾸고 현재 테마는 유지합니다."
        Accessible.checkable: true
        Accessible.checked: card.favorite
        onClicked: card.favoriteRequested()
        ToolTip.visible: hovered
        ToolTip.delay: 700
        ToolTip.text: card.favorite ? "즐겨찾기에서 빼기" : "즐겨찾기에 담기"
        PointerPull { id: favoritePull; objectName: "favoritePointerPull"; control: favoriteButton; theme: card.theme; pressed: favoriteButton.down }
        background: Rectangle {
            transform: Translate { x: favoritePull.offset.x; y: favoritePull.offset.y }
            anchors.centerIn: parent
            width: 40
            height: 40
            radius: Math.max(4, Math.min(card.theme.radius, 14))
            color: favoriteButton.down ? card.theme.pressed
                : card.favorite ? card.theme.tint : favoriteButton.hovered ? card.theme.hover : card.theme.card
            border.width: favoriteButton.visualFocus ? 2 : 1
            border.color: favoriteButton.visualFocus || card.favorite ? card.theme.berry : card.theme.stroke
        }
        contentItem: Text {
            transform: Translate { x: favoritePull.offset.x; y: favoritePull.offset.y }
            text: card.favorite ? "♥" : "♡"
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            font.family: card.theme.fontFamily
            font.pixelSize: 24
            color: card.theme.berry
        }
    }
}
