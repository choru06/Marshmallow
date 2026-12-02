pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

ColumnLayout {
    id: settings
    required property var theme
    readonly property var options: theme.editingOptions
    readonly property var materialChoices: [{id: "inherit", name: "전체 재질 따르기"}].concat(theme.materialCatalog)
    spacing: 10

    Text {
        Layout.fillWidth: true
        text: "6. 부위마다 다른 촉감"
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: settings.theme.fontFamily
        font.variableAxes: settings.theme.fontAxes(Font.Bold)
        font.weight: Font.Bold
        font.pixelSize: 17
        color: settings.theme.ink
        Accessible.role: Accessible.Heading
    }
    Text {
        Layout.fillWidth: true
        text: "유리 패널에 푸딩 버튼을 얹어 볼까요? 색과 효과는 함께 쓰고, 재질만 따로 고를 수 있어요."
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
        color: settings.theme.secondary
    }
    Repeater {
        model: [
            {id: "panel", name: "패널·아일랜드·알림"},
            {id: "dock", name: "독·상단칩"},
            {id: "widget", name: "위젯"},
            {id: "control", name: "버튼"}
        ]
        ColumnLayout {
            id: role
            required property var modelData
            Layout.fillWidth: true
            spacing: 5
            Text {
                Layout.fillWidth: true
                text: role.modelData.name
                textFormat: Text.PlainText
                font.family: settings.theme.fontFamily
                font.pixelSize: 13
                color: settings.theme.secondary
            }
            ComboBox {
                id: choice
                objectName: "surfaceMaterial_" + role.modelData.id
                Layout.fillWidth: true
                implicitHeight: 50
                focusPolicy: Qt.StrongFocus
                model: settings.materialChoices
                textRole: "name"
                valueRole: "id"
                currentIndex: {
                    const overrides = settings.options.surfaceMaterials || {};
                    const selected = overrides[role.modelData.id] || "inherit";
                    const index = settings.materialChoices.findIndex(item => item.id === selected);
                    return index >= 0 ? index : 0;
                }
                Accessible.name: role.modelData.name + " 재질"
                Accessible.description: "전체 재질을 따르거나 이 부위에만 다른 재질을 고르세요."
                onActivated: settings.theme.setSurfaceMaterial(role.modelData.id, currentValue)
                leftPadding: 14
                rightPadding: 36
                contentItem: Text {
                    text: choice.displayText
                    textFormat: Text.PlainText
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    font.family: settings.theme.fontFamily
                    font.pixelSize: 14
                    color: settings.theme.ink
                }
                indicator: Text {
                    x: choice.width - width - 15
                    y: (choice.height - height) / 2
                    text: "⌄"
                    font.pixelSize: 22
                    color: settings.theme.berry
                }
                background: Rectangle {
                    radius: 15
                    color: choice.down ? settings.theme.pressed : choice.hovered ? settings.theme.hover : settings.theme.card
                    border.width: choice.visualFocus || choice.popup.visible ? 2 : 1
                    border.color: choice.visualFocus || choice.popup.visible ? settings.theme.berry : settings.theme.stroke
                }
                delegate: ItemDelegate {
                    id: materialOption
                    required property var modelData
                    required property int index
                    width: choice.width - 12
                    height: 48
                    padding: 12
                    highlighted: choice.highlightedIndex === index
                    Accessible.name: modelData.name
                    contentItem: Text {
                        text: materialOption.modelData.name
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                        elide: Text.ElideRight
                        font.family: settings.theme.fontFamily
                        font.pixelSize: 14
                        color: settings.theme.ink
                    }
                    background: Rectangle {
                        radius: 11
                        color: materialOption.down ? settings.theme.pressed
                            : materialOption.highlighted ? settings.theme.tint : "transparent"
                    }
                }
                popup: Popup {
                    y: choice.height + 4
                    width: choice.width
                    padding: 6
                    margins: 12
                    implicitHeight: Math.min(materialList.contentHeight + 12,
                        Math.max(60, (choice.Window.window ? choice.Window.window.height : 320) - 24), 300)
                    contentItem: ListView {
                        id: materialList
                        clip: true
                        implicitHeight: contentHeight
                        model: choice.popup.visible ? choice.delegateModel : null
                        currentIndex: choice.highlightedIndex
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollIndicator.vertical: ScrollIndicator {}
                    }
                    background: Rectangle {
                        radius: 18
                        color: settings.theme.paper
                        border.width: 1
                        border.color: settings.theme.stroke
                    }
                }
            }
        }
    }
    TouchButton {
        objectName: "resetSurfaceMaterials"
        theme: settings.theme
        Layout.fillWidth: true
        text: "모두 전체 재질로"
        label: "모든 부위가 전체 재질을 따르도록 되돌리기"
        enabled: {
            const overrides = settings.options.surfaceMaterials || {};
            return ["panel", "dock", "widget", "control"].some(role => overrides[role] && overrides[role] !== "inherit");
        }
        onClicked: settings.theme.setOption("surfaceMaterials", {panel: "inherit", dock: "inherit", widget: "inherit", control: "inherit"})
    }
}
