pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Independent finish layers: the base material and toppings stay editable.
ColumnLayout {
    id: settings
    required property var theme
    required property var previewTheme
    readonly property var options: theme.editingOptions
    readonly property var layers: options.effectLayers || []
    spacing: 10

    function toggleLayer(id) {
        const selected = layers.indexOf(id) >= 0;
        if (!selected && layers.length >= 2) return;
        theme.setOption("effectLayers", selected ? layers.filter(layer => layer !== id) : layers.concat([id]));
    }

    Text {
        Layout.fillWidth: true
        text: "4. 반짝이는 마법"
        textFormat: Text.PlainText
        font.family: settings.theme.fontFamily
        font.variableAxes: settings.theme.fontAxes(Font.Bold)
        font.weight: Font.Bold
        font.pixelSize: 17
        color: settings.theme.ink
        Accessible.role: Accessible.Heading
    }
    Text {
        objectName: "effectLayerStatus"
        Layout.fillWidth: true
        text: settings.layers.length === 2
            ? "두 겹을 골랐어요. 다른 효과를 넣으려면 하나를 먼저 꺼 주세요."
            : "재질 위에 효과를 두 겹까지 얹어 보세요. 지금 " + settings.layers.length + " / 2겹"
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
        color: settings.theme.secondary
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 360 ? 3 : 2
        columnSpacing: 8
        rowSpacing: 8
        Repeater {
            model: settings.theme.effectCatalog
            Button {
                id: effect
                required property var modelData
                readonly property bool selected: settings.layers.indexOf(modelData.id) >= 0
                objectName: "effect_" + modelData.id
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                implicitHeight: 98
                padding: 8
                enabled: selected || settings.layers.length < 2
                opacity: enabled ? 1 : 0.5
                focusPolicy: Qt.StrongFocus
                Accessible.role: Accessible.CheckBox
                Accessible.name: modelData.name
                Accessible.description: modelData.note + ". 효과를 두 겹까지 선택할 수 있습니다."
                Accessible.checkable: true
                Accessible.checked: selected
                onClicked: settings.toggleLayer(modelData.id)
                ToolTip.visible: hovered && enabled
                ToolTip.delay: 700
                ToolTip.text: modelData.note
                background: Rectangle {
                    radius: 18
                    color: effect.down ? settings.theme.pressed : effect.hovered ? settings.theme.hover : settings.theme.card
                    border.width: effect.selected || effect.visualFocus ? 2 : 1
                    border.color: effect.selected || effect.visualFocus ? settings.theme.berry : settings.theme.stroke
                }
                contentItem: ColumnLayout {
                    spacing: 5
                    MaterialSurface {
                        theme: settings.previewTheme
                        materialOverride: "milk"
                        decorationOverride: "none"
                        effectLayersOverride: [effect.modelData.id]
                        effectStrengthOverride: 85
                        color: settings.previewTheme.paper
                        radius: 14
                        Layout.fillWidth: true
                        Layout.preferredHeight: 48
                        Text {
                            anchors.centerIn: parent
                            text: effect.selected ? "✓" : "✧"
                            color: settings.previewTheme.berry
                            font.pixelSize: 18
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: effect.modelData.name
                        textFormat: Text.PlainText
                        horizontalAlignment: Text.AlignHCenter
                        font.family: settings.theme.fontFamily
                        font.pixelSize: 13
                        color: settings.theme.ink
                        elide: Text.ElideRight
                    }
                }
            }
        }
    }
    Group {
        theme: settings.theme
        AdjustRow {
            theme: settings.theme
            title: "효과 농도"
            keyName: "effectStrength"
            value: settings.options.effectStrength
            minimum: 0
            maximum: 100
            increment: 5
            unit: "%"
            enabled: settings.layers.length > 0
            divider: false
            onSettled: amount => settings.theme.setOption("effectStrength", amount)
        }
    }
    Text {
        Layout.fillWidth: true
        text: "효과는 가장자리에 은은하게 놓입니다. 계속 움직이지 않아 편안하게 감상할 수 있어요."
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
        color: settings.theme.secondary
    }
}
