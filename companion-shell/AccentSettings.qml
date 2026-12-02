pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "AppearanceColors.js" as AppearanceColors

ColumnLayout {
    id: settings
    objectName: "accentSettings"
    required property var theme
    readonly property var options: theme.editingOptions
    readonly property string requestedAccent: options.customAccent
    readonly property string draftColor: AppearanceColors.normalizeHex(accentInput.text)
    readonly property string previewSeed: draftColor || requestedAccent
    readonly property var previewOptions: Object.assign({}, options, {customAccent: previewSeed,
        customColorsEnabled: false, accentMode: options.accentMode})
    readonly property var lightPalette: theme.lightPalettes[options.flavour]
    readonly property var darkPalette: theme.darkPalettes ? theme.darkPalettes[options.flavour] : null
    property bool validationAttempted: false
    spacing: 12
    onRequestedAccentChanged: Qt.callLater(syncAccentInput)
    function syncAccentInput() {
        if (accentInput && !accentInput.activeFocus) accentInput.text = requestedAccent.toUpperCase();
    }
    Component.onCompleted: accentInput.text = requestedAccent.toUpperCase()
    function applyColor(value) {
        const color = AppearanceColors.normalizeHex(value);
        validationAttempted = true;
        if (!color) {
            accentInput.forceActiveFocus(Qt.OtherFocusReason);
            return false;
        }
        return theme.setOptions({accentMode: "custom", customAccent: color, customColorsEnabled: false}, "강조색을 적용했습니다.");
    }
    function chooseColor(color) {
        accentInput.text = color.toUpperCase();
        return applyColor(color);
    }

    component Caption: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: settings.theme.secondary
        font.family: settings.theme.fontFamily
        font.variableAxes: settings.theme.fontAxes(Font.Normal)
        font.pixelSize: settings.theme.typeScale.caption + 1
    }
    Caption { text: "나만의 강조색과 모서리"; Accessible.role: Accessible.Heading }
    Caption { text: "터치 셸에 적용됩니다. Plasma와 앱 자체 테마의 색상은 각 테마 설정을 따릅니다." }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 620 ? 2 : 1
        columnSpacing: 28
        rowSpacing: 16
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            spacing: 12
            Segmented {
                objectName: "accentMode"
                theme: settings.theme
                Layout.fillWidth: true
                label: "강조색 선택"
                options: [["palette", "테마 색상"], ["custom", "직접 고르기"]]
                current: settings.options.accentMode
                onChosen: value => settings.theme.setOptions({accentMode: value, customColorsEnabled: false})
            }
            ColumnLayout {
                Layout.fillWidth: true
                enabled: settings.options.accentMode === "custom"
                opacity: enabled ? 1 : 0.5
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    TextField {
                        id: accentInput
                        objectName: "customAccentInput"
                        Layout.fillWidth: true
                        implicitHeight: 52
                        maximumLength: 32
                        placeholderText: "#336699"
                        Accessible.name: "직접 고른 강조색"
                        Accessible.description: "샵과 여섯 자리 16진수로 입력하세요. 예: #336699"
                        selectByMouse: true
                        inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhPreferLowercase
                        leftPadding: 14
                        rightPadding: 14
                        font.family: settings.theme.fontFamily
                        font.pixelSize: settings.theme.typeScale.body
                        color: settings.theme.ink
                        placeholderTextColor: settings.theme.secondary
                        selectionColor: settings.theme.berry
                        selectedTextColor: settings.theme.paper
                        onTextEdited: settings.validationAttempted = false
                        onAccepted: settings.applyColor(text)
                        background: Rectangle {
                            radius: settings.options.surfaceRadius
                            color: settings.theme.card
                            border.width: accentInput.activeFocus ? 2 : 0
                            border.color: settings.theme.berry
                        }
                    }
                    TouchButton {
                        objectName: "applyCustomAccent"
                        theme: settings.theme
                        text: "적용"
                        label: "입력한 강조색 적용"
                        baseHeight: 52
                        onClicked: settings.applyColor(accentInput.text)
                    }
                }
                Caption {
                    objectName: "accentValidation"
                    text: settings.validationAttempted && !settings.draftColor
                        ? "#과 0–9, A–F 여섯 자리로 입력해 주세요. 예: #336699"
                        : "입력하는 동안 미리 볼 수 있습니다. 적용을 누르면 저장됩니다."
                    color: settings.validationAttempted && !settings.draftColor ? settings.theme.berry : settings.theme.secondary
                    Accessible.role: settings.validationAttempted && !settings.draftColor ? Accessible.AlertMessage : Accessible.StaticText
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    Repeater {
                        model: [
                            {color: "#b34f70", name: "장미"}, {color: "#3978ba", name: "바다"},
                            {color: "#428966", name: "숲"}, {color: "#8b65b8", name: "포도"},
                            {color: "#d38a31", name: "노을"}, {color: "#626b78", name: "흑연"}
                        ]
                        Button {
                            id: chip
                            required property var modelData
                            objectName: "accentSwatch_" + modelData.name
                            width: 48
                            height: 48
                            focusPolicy: Qt.StrongFocus
                            Accessible.name: modelData.name + " 강조색"
                            Accessible.role: Accessible.RadioButton
                            Accessible.checkable: true
                            Accessible.checked: settings.options.customAccent.toLowerCase() === modelData.color.toLowerCase()
                            onClicked: settings.chooseColor(modelData.color)
                            ToolTip.visible: hovered || visualFocus
                            ToolTip.text: modelData.name
                            background: Rectangle {
                                radius: settings.options.surfaceRadius
                                color: chip.down || chip.visualFocus ? settings.theme.pressed : settings.theme.card
                                border.width: chip.visualFocus || settings.options.customAccent.toLowerCase() === chip.modelData.color.toLowerCase() ? 2 : 0
                                border.color: settings.theme.berry
                            }
                            contentItem: Item {
                                Rectangle {
                                    anchors.centerIn: parent
                                    width: 24
                                    height: 24
                                    radius: 12
                                    color: chip.modelData.color
                                }
                            }
                        }
                    }
                }
            }
            Caption {
                text: "선택한 색이 너무 밝거나 어두우면 글자 대비가 4.5:1 이상이 되도록 밝기를 조정합니다."
            }
            Group {
                theme: settings.theme
                AdjustRow {
                    theme: settings.theme
                    title: "둥글기"
                    keyName: "surfaceRadius"
                    value: settings.options.surfaceRadius
                    minimum: 8
                    maximum: 40
                    increment: 2
                    unit: "px"
                    divider: false
                    onSettled: amount => settings.theme.setOption("surfaceRadius", amount)
                }
            }
            Caption { text: "카드와 일반 버튼의 모서리를 바꿉니다. 화면 가장자리는 ‘화면 모서리’에서 조절합니다." }
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            spacing: 10
            Caption { text: "미리보기"; Accessible.role: Accessible.Heading }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 300 && settings.darkPalette ? 2 : 1
                columnSpacing: 10
                rowSpacing: 10
                AccentPreview {
                    objectName: "accentLightPreview"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 1
                    theme: settings.theme
                    samplePalette: settings.lightPalette
                    themeOptions: settings.previewOptions
                    dark: false
                    title: "밝은 화면"
                    seed: settings.previewSeed
                    custom: settings.options.accentMode === "custom"
                    cornerRadius: settings.options.surfaceRadius
                }
                AccentPreview {
                    objectName: "accentDarkPreview"
                    visible: settings.darkPalette !== null
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 1
                    theme: settings.theme
                    samplePalette: settings.darkPalette || settings.lightPalette
                    themeOptions: settings.previewOptions
                    dark: true
                    title: "어두운 화면"
                    seed: settings.previewSeed
                    custom: settings.options.accentMode === "custom"
                    cornerRadius: settings.options.surfaceRadius
                }
            }
            Caption { text: "불투명 카드와 버튼 기준입니다. 반투명 표면은 배경에 따라 다르게 보일 수 있습니다." }
        }
    }
}
