pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Independent finish layers: the base material and toppings stay editable.
ColumnLayout {
    id: settings
    Layout.preferredWidth: 1
    required property var theme
    required property var previewTheme
    property var options: theme.editingOptions
    property var editOption: (key,value) => theme.setOption(key,value)
    readonly property var layers: options.effectLayers || []
    spacing: 10

    function toggleLayer(id) {
        const selected = layers.indexOf(id) >= 0;
        if (!selected && layers.length >= 2) return;
        editOption("effectLayers", selected ? layers.filter(layer => layer !== id) : layers.concat([id]));
    }

    Text {
        Layout.fillWidth: true
        text: "효과"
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
            ? "2개 선택됨 · 바꾸려면 하나를 끄세요."
            : "최대 2개"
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
                readonly property bool iridescent: modelData.id === "prism" || modelData.id === "aurora"
                readonly property real sampleRadius: Math.min(24, Math.max(0, background.radius - padding))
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
                    radius: Math.min(width / 2, height / 2, settings.theme.radius)
                    color: effect.down ? settings.theme.pressed : effect.hovered ? settings.theme.hover : settings.theme.card
                    border.width: effect.selected || effect.visualFocus ? 2 : 1
                    border.color: effect.selected || effect.visualFocus ? settings.theme.berry : settings.theme.stroke
                }
                contentItem: ColumnLayout {
                    spacing: 5
                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 48
                        // Inset the face by 1.5px to expose a quiet glass rim.
                        // Keep the full-size effect painter out of these tiny swatches.
                        Rectangle {
                            anchors.fill: parent
                            visible: effect.iridescent && !settings.theme.highContrast
                            radius: effect.sampleRadius
                            gradient: Gradient {
                                orientation: effect.modelData.id === "prism" ? Gradient.Horizontal : Gradient.Vertical
                                GradientStop {
                                    position: 0
                                    color: Qt.tint(settings.previewTheme.paper,
                                        Qt.hsva((settings.previewTheme.berry.hsvHue + 0.92) % 1, 0.24, 0.94, 0.55))
                                }
                                GradientStop { position: 0.5; color: settings.previewTheme.tint }
                                GradientStop {
                                    position: 1
                                    color: Qt.tint(settings.previewTheme.paper,
                                        Qt.hsva((settings.previewTheme.berry.hsvHue + 0.16) % 1, 0.24, 0.94, 0.55))
                                }
                            }
                            Accessible.ignored: true
                        }
                        MaterialSurface {
                            anchors.fill: parent
                            anchors.margins: effect.iridescent && !settings.theme.highContrast ? 1.5 : 0
                            theme: settings.previewTheme
                            materialOverride: "milk"
                            decorationOverride: "none"
                            effectLayersOverride: effect.iridescent ? [] : [effect.modelData.id]
                            effectStrengthOverride: 85
                            color: settings.previewTheme.paper
                            radius: Math.max(0, effect.sampleRadius - anchors.margins)
                            border.width: settings.theme.highContrast ? 1 : 0
                            border.color: settings.theme.stroke
                            Accessible.ignored: true
                        }
                        Rectangle {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.leftMargin: 10
                            anchors.topMargin: 8
                            width: 18
                            height: 1.5
                            radius: 0.75
                            visible: effect.iridescent && !settings.theme.highContrast
                            color: Qt.rgba(1, 1, 1, 0.55)
                            Accessible.ignored: true
                        }
                        Text {
                            anchors.centerIn: parent
                            visible: effect.selected
                            text: "✓"
                            color: settings.previewTheme.berry
                            font.family: settings.theme.fontFamily
                            font.pixelSize: 18
                            Accessible.ignored: true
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
            onSettled: amount => settings.editOption("effectStrength", amount)
        }
    }
}
