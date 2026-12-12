pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "ThemeCatalog.js" as Catalog

// Applying a recipe and keeping a favourite are independent keyboard targets.
Item {
    id: card
    required property var theme
    required property var recipe
    property bool chosen: false
    property bool favorite: false
    property bool staged: false
    property bool applicationEnabled: true
    property bool renderSpecimen: true
    property string scope: "all"
    property string targetRole: "global"
    property var previewBase: Catalog.previewContext(theme.editingOptions, scope, targetRole)
    readonly property var ingredientPatch: Catalog.recipePatch(recipe.id, scope, previewBase, targetRole)
    readonly property string ingredientLabel: Catalog.ingredientSummary(ingredientPatch,scope,targetRole)
    readonly property var previewValues: Object.assign({}, previewBase, ingredientPatch || {})
    signal clicked()
    signal favoriteRequested()
    z: (applyButton.pressed || applyButton.down || applyPull.activeMotion
        || favoriteButton.pressed || favoriteButton.down || favoritePull.activeMotion) ? 20 : 0
    // Footer height follows wrapped text and the 48px favorite target.
    // Width is assigned by the gallery; no fixed two-line clipping of the
    // ingredient details or enlarged accessibility text.
    implicitHeight: Math.max(192, 142 + Math.max(48, footerText.implicitHeight))
    implicitWidth: 192
    property bool snappingMotion: false
    MotionStyle {
        id: motion
        theme: card.theme
        channel: "controls"
        onSignatureChanged: {
            if (!applyFace || !favoriteFace) return;
            card.snappingMotion = true;
            applyFace.color = Qt.binding(() => applyFace.targetColor);
            favoriteFace.color = Qt.binding(() => favoriteFace.targetColor);
            applyFace.border.color = Qt.binding(() => applyFace.targetBorder);
            favoriteFace.border.color = Qt.binding(() => favoriteFace.targetBorder);
            card.snappingMotion = false;
        }
    }

    Button {
        id: applyButton
        objectName: "themeRecipe_" + card.recipe.id
        readonly property bool chosen: card.chosen
        readonly property bool strongPress: chosen && (pressed || down || applyPull.tracking) && !!card.theme.pressedStrong
        anchors.fill: parent
        z: (pressed || down || applyPull.activeMotion) ? 2 : 0
        padding: 8
        focusPolicy: Qt.StrongFocus
        enabled: card.applicationEnabled
        // Multiple recipes can share an ingredient, so a partial match is
        // not a mutually exclusive radio selection.
        Accessible.role: card.scope === "all" ? Accessible.RadioButton : Accessible.Button
        Accessible.name: card.recipe.name
        Accessible.description: (card.staged ? "조합판에 추가. " : "")
            + (card.scope !== "all" && card.chosen ? "현재 요소와 같음. " : "")
            + (card.ingredientLabel ? "가져올 요소: " + card.ingredientLabel + ". " : "") + card.recipe.note
        Accessible.checkable: card.scope === "all"
        Accessible.checked: card.scope === "all" && card.chosen
        Accessible.onPressAction: if (enabled) card.clicked()
        onClicked: card.clicked()
        Keys.onPressed: event => {
            if ((event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter)
                    || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                event.accepted = false;
                return;
            }
            event.accepted = true;
            if (!event.isAutoRepeat && applyButton.enabled) applyButton.click();
        }
        PointerPull { id: applyPull; objectName: "recipePointerPull"; control: applyButton; theme: card.theme; pressed: applyButton.pressed || applyButton.down }
        background: Item {
            property alias radius: applyFace.radius
            Rectangle {
                id: applyFace
                objectName: "recipeFace"
                anchors.fill: parent
                transform: Translate { x: applyPull.offset.x; y: applyPull.offset.y }
                radius: Math.min(width / 2, height / 2, card.theme.radius)
                readonly property color targetColor: applyButton.strongPress ? card.theme.pressedStrong
                    : applyButton.visualFocus || applyButton.pressed || applyButton.down || applyPull.tracking ? card.theme.pressed
                    : card.chosen ? card.theme.tint : applyButton.hovered ? card.theme.hover : card.theme.card
                color: targetColor
                border.width: card.theme.highContrast || card.chosen ? 2 : 1
                readonly property color targetBorder: card.chosen ? card.theme.berry : card.theme.stroke
                border.color: targetBorder
                Behavior on border.color {
                    enabled: motion.enabled && !card.snappingMotion
                    ColorAnimation { duration: motion.duration("fade") }
                }
                Behavior on color {
                    enabled: motion.enabled && !card.snappingMotion
                    ColorAnimation { duration: motion.duration((applyButton.pressed || applyButton.down || applyPull.tracking) ? "press" : "fade") }
                }
            }
            Rectangle {
                objectName: "recipeFocusRing"
                visible: applyButton.visualFocus
                anchors.fill: parent
                anchors.margins: -3
                transform: Translate { x: applyPull.offset.x; y: applyPull.offset.y }
                radius: applyFace.radius + 3
                color: "transparent"
                border.width: card.theme.highContrast ? 3 : 2
                border.color: card.theme.berry
            }
        }
        contentItem: ColumnLayout {
            transform: Translate { x: applyPull.offset.x; y: applyPull.offset.y }
            spacing: 8
            ThemePreview {
                objectName: "recipeSpecimen_" + card.recipe.id
                theme: card.theme
                values: card.previewValues
                compact: true
                renderSpecimen: card.renderSpecimen
                backdropRadius: Math.max(0, applyFace.radius - applyButton.padding)
                Layout.fillWidth: true
                Layout.preferredHeight: 116
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0
                // Shape as well as tint, with a fixed slot to avoid reflow.
                Item {
                    Layout.preferredWidth: 16
                    Layout.minimumWidth: 16
                    Layout.fillHeight: true
                    ControlTileMark {
                        objectName: "recipeSelectionMark"
                        anchors.verticalCenter: parent.verticalCenter
                        visible: card.chosen
                        color: applyButton.strongPress ? card.theme.paper : card.theme.berry
                        markColor: applyButton.strongPress ? card.theme.pressedStrong : card.theme.paper
                    }
                }
                ColumnLayout {
                    id: footerText
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.alignment: Qt.AlignVCenter
                    spacing: 3
                    Text {
                        Layout.fillWidth: true
                        objectName: "recipeTitle"
                        text: card.recipe.name
                        textFormat: Text.PlainText
                        font.family: card.theme.fontFamily
                        font.variableAxes: card.theme.fontAxes(Font.DemiBold)
                        font.weight: Font.DemiBold
                        font.pixelSize: card.theme.typeScale.control
                        color: applyButton.strongPress ? card.theme.paper : card.theme.ink
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }
                    Text {
                        objectName: "recipeIngredientSummary"
                        Layout.fillWidth: true
                        visible: !!card.ingredientLabel
                        text: card.ingredientLabel
                        textFormat: Text.PlainText
                        font.family: card.theme.fontFamily
                        font.variableAxes: card.theme.fontAxes(Font.Normal)
                        font.pixelSize: card.theme.typeScale.caption + 1
                        color: applyButton.strongPress ? card.theme.paper : card.theme.secondary
                        wrapMode: Text.Wrap
                        Accessible.ignored: true
                    }
                }
                Item { Layout.preferredWidth: 50; Layout.minimumWidth: 50 }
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
        readonly property bool strongPress: card.favorite && (pressed || down || favoritePull.tracking) && !!card.theme.pressedStrong
        z: (pressed || down || favoritePull.activeMotion) ? 3 : 1
        width: 48
        height: 48
        padding: 0
        focusPolicy: Qt.StrongFocus
        Accessible.role: Accessible.CheckBox
        Accessible.name: card.recipe.name + (card.favorite ? " 즐겨찾기에서 빼기" : " 즐겨찾기에 담기")
        Accessible.description: "즐겨찾기만 바꾸고 현재 테마는 유지합니다."
        Accessible.checkable: true
        Accessible.checked: card.favorite
        Accessible.onToggleAction: if (enabled) card.favoriteRequested()
        onClicked: card.favoriteRequested()
        Keys.onPressed: event => {
            if ((event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter)
                    || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                event.accepted = false;
                return;
            }
            event.accepted = true;
            if (!event.isAutoRepeat && favoriteButton.enabled) favoriteButton.click();
        }
        ToolTip.visible: hovered
        ToolTip.delay: 700
        ToolTip.text: card.favorite ? "즐겨찾기에서 빼기" : "즐겨찾기에 담기"
        PointerPull { id: favoritePull; objectName: "favoritePointerPull"; control: favoriteButton; theme: card.theme; pressed: favoriteButton.pressed || favoriteButton.down }
        background: Item {
            Rectangle {
                id: favoriteFace
                objectName: "favoriteFace"
                anchors.centerIn: parent
                width: 40
                height: 40
                transform: Translate { x: favoritePull.offset.x; y: favoritePull.offset.y }
                radius: Math.min(height / 2, Catalog.controlRadius(card.theme))
                readonly property color targetColor: favoriteButton.strongPress ? card.theme.pressedStrong
                    : favoriteButton.visualFocus || favoriteButton.pressed || favoriteButton.down || favoritePull.tracking ? card.theme.pressed
                    : card.favorite ? card.theme.tint : favoriteButton.hovered ? card.theme.hover : card.theme.card
                color: targetColor
                border.width: card.theme.highContrast ? 2 : 1
                readonly property color targetBorder: card.favorite ? card.theme.berry : card.theme.stroke
                border.color: targetBorder
                Behavior on border.color {
                    enabled: motion.enabled && !card.snappingMotion
                    ColorAnimation { duration: motion.duration("fade") }
                }
                Behavior on color {
                    enabled: motion.enabled && !card.snappingMotion
                    ColorAnimation { duration: motion.duration((favoriteButton.pressed || favoriteButton.down || favoritePull.tracking) ? "press" : "fade") }
                }
            }
            Rectangle {
                objectName: "favoriteFocusRing"
                visible: favoriteButton.visualFocus
                anchors.centerIn: parent
                width: 46
                height: 46
                transform: Translate { x: favoritePull.offset.x; y: favoritePull.offset.y }
                radius: favoriteFace.radius + 3
                color: "transparent"
                border.width: card.theme.highContrast ? 3 : 2
                border.color: card.theme.berry
            }
        }
        contentItem: Text {
            transform: Translate { x: favoritePull.offset.x; y: favoritePull.offset.y }
            text: card.favorite ? "♥" : "♡"
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            font.family: card.theme.fontFamily
            font.pixelSize: 24
            color: favoriteButton.strongPress ? card.theme.paper : card.theme.berry
        }
    }
}
