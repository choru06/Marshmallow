pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: studio
    objectName: "themeStudio"
    required property var theme
    property bool blurAvailable: false
    readonly property var options: theme.editingOptions
    property string mode: "recipes"
    signal openProfiles()
    property string observedAccent: ""
    property string observedTint: ""
    spacing: 18

    function catalogueName(catalogue, value) {
        for (const item of catalogue) if (item.id === value) return item.name;
        return value;
    }
    readonly property string selectionName: theme.activeThemeRecipe
        ? catalogueName(theme.themeRecipes, theme.activeThemeRecipe) : "나만의 조합"
    // Keep unsaved input while moving between fields and the apply button.
    // External recipes/imports and failed writes synchronize the fields again.
    function syncColorFields(force) {
        if (!accentField || !tintField || !options) return;
        if (force || observedAccent !== options.customAccent) {
            observedAccent = options.customAccent;
            accentField.text = observedAccent;
        }
        if (force || observedTint !== options.customTint) {
            observedTint = options.customTint;
            tintField.text = observedTint;
        }
    }
    onOptionsChanged: syncColorFields(false)
    Component.onCompleted: syncColorFields(true)
    function applyColors() {
        if (!accentField.acceptableInput || !tintField.acceptableInput) return;
        theme.setOptions({customAccent: accentField.text, customTint: tintField.text, customColorsEnabled: true});
    }

    component Caption: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: studio.theme.fontFamily
        font.variableAxes: studio.theme.fontAxes(Font.Normal)
        font.pixelSize: studio.theme.typeScale.caption + 1
        color: studio.theme.secondary
    }
    component Heading: Caption {
        font.pixelSize: 17
        font.weight: Font.Bold
        font.variableAxes: studio.theme.fontAxes(Font.Bold)
        color: studio.theme.ink
        Accessible.role: Accessible.Heading
    }
    component Section: ColumnLayout {
        Layout.fillWidth: true
        Layout.alignment: Qt.AlignTop
        spacing: 10
    }
    component ColorField: TextField {
        Layout.fillWidth: true
        implicitHeight: 52
        leftPadding: 14
        rightPadding: 12
        maximumLength: 7
        selectByMouse: true
        inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
        validator: RegularExpressionValidator { regularExpression: /^#[0-9a-fA-F]{6}$/ }
        color: studio.theme.ink
        placeholderTextColor: studio.theme.secondary
        selectionColor: studio.theme.berry
        selectedTextColor: studio.theme.paper
        font.family: studio.theme.fontFamily
        font.pixelSize: 15
        background: Rectangle {
            radius: 14
            color: studio.theme.card
            border.width: parent.activeFocus ? 2 : 1
            border.color: parent.activeFocus ? studio.theme.berry : studio.theme.stroke
        }
        onAccepted: studio.applyColors()
    }

    Rectangle {
        Layout.fillWidth: true
        implicitHeight: hero.implicitHeight + 28
        radius: 24
        color: studio.theme.card
        border.width: 1
        border.color: studio.theme.stroke
        GridLayout {
            id: hero
            anchors.fill: parent
            anchors.margins: 14
            columns: width >= 540 ? 2 : 1
            columnSpacing: 20
            rowSpacing: 14
            ThemePreview {
                id: livePreview
                objectName: "liveThemePreview"
                theme: studio.theme
                values: studio.options
                Layout.fillWidth: true
                Layout.preferredWidth: 260
                Layout.preferredHeight: 172
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: 270
                spacing: 8
                Caption {
                    text: "마시멜로 테마 공방"
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    color: studio.theme.berry
                }
                Heading {
                    objectName: "activeThemeName"
                    text: studio.selectionName
                    font.pixelSize: 23
                }
                Caption {
                    text: studio.catalogueName(studio.theme.materialCatalog, studio.options.material)
                          + " · " + studio.catalogueName(studio.theme.decorationCatalog, studio.options.decoration)
                }
                Caption { text: "마음에 드는 테마에서 시작해 색과 촉감을 하나씩 섞어 보세요." }
                TouchButton {
                    objectName: "saveThemeCombination"
                    theme: studio.theme
                    text: "이 조합 저장"
                    label: "프리셋에서 현재 테마 조합 저장"
                    accent: true
                    onClicked: studio.openProfiles()
                }
            }
        }
    }

    Segmented {
        objectName: "themeStudioMode"
        theme: studio.theme
        Layout.fillWidth: true
        label: "테마 꾸미기 방식"
        options: [["recipes", "테마 고르기"], ["mix", "직접 조합"]]
        current: studio.mode
        onChosen: value => studio.mode = value
    }

    ColumnLayout {
        visible: studio.mode === "recipes"
        Layout.fillWidth: true
        spacing: 12
        Caption { text: "푸딩의 캐러멜층부터 유리의 반사광까지. 고른 테마는 언제든 다시 조합할 수 있습니다." }
        GridLayout {
            Layout.fillWidth: true
            columns: width >= 630 ? 3 : width >= 260 ? 2 : 1
            columnSpacing: 10
            rowSpacing: 10
            Repeater {
                model: studio.theme.themeRecipes
                ThemeRecipeCard {
                    required property var modelData
                    theme: studio.theme
                    recipe: modelData
                    chosen: studio.theme.activeThemeRecipe === modelData.id
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    onClicked: { studio.theme.applyThemeRecipe(modelData.id); studio.syncColorFields(true); }
                }
            }
        }
    }

    GridLayout {
        visible: studio.mode === "mix"
        Layout.fillWidth: true
        columns: width >= 620 ? 2 : 1
        columnSpacing: 24
        rowSpacing: 24

        Section {
            Heading { text: "1. 바탕 팔레트" }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 330 ? 4 : 2
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: studio.theme.flavours
                    Button {
                        id: swatch
                        required property string modelData
                        readonly property var sample: studio.theme.palettes[modelData]
                        readonly property bool chosen: studio.options.flavour === modelData
                        objectName: "colour" + modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: 90
                        focusPolicy: Qt.StrongFocus
                        Accessible.name: sample.name
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: chosen
                        onClicked: studio.theme.setOption("flavour", modelData)
                        background: Rectangle {
                            radius: 17
                            color: swatch.down ? studio.theme.pressed : swatch.sample.card
                            border.width: swatch.chosen || swatch.visualFocus ? 2 : 1
                            border.color: swatch.chosen || swatch.visualFocus ? swatch.sample.berry : studio.theme.stroke
                        }
                        contentItem: ColumnLayout {
                            spacing: 6
                            Item {
                                Layout.alignment: Qt.AlignHCenter
                                implicitWidth: 46
                                implicitHeight: 28
                                Rectangle { width: 28; height: 28; radius: 14; color: swatch.sample.tint }
                                Rectangle { x: 18; width: 28; height: 28; radius: 14; color: swatch.sample.berry }
                            }
                            Text {
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignHCenter
                                text: swatch.sample.name
                                color: swatch.sample.ink
                                font.family: studio.theme.fontFamily
                                font.pixelSize: 13
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
            Group {
                theme: studio.theme
                ListRow {
                    objectName: "customColorsToggle"
                    theme: studio.theme
                    toggle: true
                    text: "직접 고른 색 사용"
                    current: studio.options.customColorsEnabled
                    divider: false
                    onClicked: studio.theme.toggleOption("customColorsEnabled")
                }
            }
            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 10
                rowSpacing: 6
                Caption { text: "강조색" }
                Caption { text: "바탕 물감" }
                ColorField {
                    id: accentField
                    objectName: "customAccentField"
                    placeholderText: "#A34F70"
                    Accessible.name: "사용자 강조색 6자리 HEX"
                }
                ColorField {
                    id: tintField
                    objectName: "customTintField"
                    placeholderText: "#F5CEDB"
                    Accessible.name: "사용자 바탕색 6자리 HEX"
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Rectangle {
                    width: 28
                    height: 28
                    radius: 10
                    color: accentField.acceptableInput ? accentField.text : studio.theme.card
                    border.width: 1
                    border.color: studio.theme.stroke
                }
                Rectangle {
                    width: 28
                    height: 28
                    radius: 10
                    color: tintField.acceptableInput ? tintField.text : studio.theme.card
                    border.width: 1
                    border.color: studio.theme.stroke
                }
                TouchButton {
                    objectName: "applyCustomColors"
                    theme: studio.theme
                    Layout.fillWidth: true
                    text: "이 색으로 섞기"
                    enabled: accentField.acceptableInput && tintField.acceptableInput
                    onClicked: studio.applyColors()
                }
            }
            Caption {
                text: !accentField.acceptableInput || !tintField.acceptableInput
                    ? "# 뒤에 6자리 색상 코드를 입력해 주세요. 예: #F5CEDB"
                    : "밝은 화면과 밤 화면에서 글자가 잘 보이도록 색의 밝기를 조절합니다. 지원 앱에는 바탕 팔레트를 사용합니다."
            }
        }

        Section {
            Heading { text: "2. 표면 재질" }
            GridLayout {
                objectName: "material"
                Layout.fillWidth: true
                columns: 3
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: studio.theme.materialCatalog
                    Button {
                        id: materialButton
                        required property var modelData
                        readonly property bool chosen: studio.options.material === modelData.id
                        objectName: "material_" + modelData.id
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: 104
                        padding: 8
                        focusPolicy: Qt.StrongFocus
                        Accessible.role: Accessible.RadioButton
                        Accessible.name: modelData.name
                        Accessible.description: modelData.note
                        Accessible.checkable: true
                        Accessible.checked: chosen
                        onClicked: studio.theme.setOption("material", modelData.id)
                        background: Rectangle {
                            radius: 18
                            color: materialButton.down ? studio.theme.pressed : studio.theme.card
                            border.width: materialButton.chosen || materialButton.visualFocus ? 2 : 1
                            border.color: materialButton.chosen || materialButton.visualFocus ? studio.theme.berry : studio.theme.stroke
                        }
                        contentItem: ColumnLayout {
                            spacing: 6
                            MaterialSurface {
                                theme: livePreview.sampleTheme
                                materialOverride: materialButton.modelData.id
                                decorationOverride: "none"
                                color: livePreview.colorForMaterial(materialButton.modelData.id)
                                radius: 16
                                Layout.fillWidth: true
                                Layout.preferredHeight: 48
                                Rectangle {
                                    anchors.centerIn: parent
                                    width: 18
                                    height: 4
                                    radius: 2
                                    color: livePreview.sampleTheme.berry
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignHCenter
                                text: materialButton.modelData.name
                                textFormat: Text.PlainText
                                font.family: studio.theme.fontFamily
                                font.pixelSize: 13
                                color: studio.theme.ink
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
            Caption {
                text: studio.theme.materialCatalog.filter(item => item.id === studio.options.material)
                      .map(item => item.note).join("")
            }
            Group {
                theme: studio.theme
                visible: studio.options.material === "translucent" || studio.options.material === "glass"
                AdjustRow {
                    theme: studio.theme
                    title: "불투명도"
                    keyName: "opacityPercent"
                    value: studio.options.opacityPercent
                    minimum: 82
                    maximum: 96
                    increment: 2
                    unit: "%"
                    divider: false
                    onSettled: amount => studio.theme.setOption("opacityPercent", amount)
                }
            }
            Caption {
                visible: (studio.options.material === "translucent" || studio.options.material === "glass") && !studio.blurAvailable
                text: "배경 흐림을 지원하지 않는 화면에서는 불투명한 표면으로 표시합니다. 유리의 반사광은 유지됩니다."
            }
        }

        Section {
            Heading { text: "3. 작은 토핑" }
            GridLayout {
                Layout.fillWidth: true
                columns: 3
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: studio.theme.decorationCatalog
                    Button {
                        id: decorationButton
                        required property var modelData
                        readonly property bool chosen: studio.options.decoration === modelData.id
                        readonly property string mark: ({none: "—", sparkles: "✦", pearls: "●", sprinkles: "╱", hearts: "♥"})[modelData.id] || "✦"
                        objectName: "decoration_" + modelData.id
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: 88
                        padding: 8
                        focusPolicy: Qt.StrongFocus
                        Accessible.role: Accessible.RadioButton
                        Accessible.name: modelData.name
                        Accessible.description: modelData.note
                        Accessible.checkable: true
                        Accessible.checked: chosen
                        onClicked: studio.theme.setOption("decoration", modelData.id)
                        background: Rectangle {
                            radius: 18
                            color: decorationButton.down ? studio.theme.pressed : studio.theme.card
                            border.width: decorationButton.chosen || decorationButton.visualFocus ? 2 : 1
                            border.color: decorationButton.chosen || decorationButton.visualFocus ? studio.theme.berry : studio.theme.stroke
                        }
                        contentItem: ColumnLayout {
                            spacing: 5
                            Text {
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignHCenter
                                text: decorationButton.mark
                                font.family: studio.theme.fontFamily
                                font.pixelSize: 25
                                color: studio.theme.berry
                            }
                            Text {
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignHCenter
                                text: decorationButton.modelData.name
                                font.family: studio.theme.fontFamily
                                font.pixelSize: 13
                                color: studio.theme.ink
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
            Caption { text: "장식은 큰 표면의 가장자리에 살짝 놓습니다." }
            Group {
                theme: studio.theme
                AdjustRow {
                    theme: studio.theme
                    title: "토핑 농도"
                    keyName: "decorationStrength"
                    value: studio.options.decorationStrength
                    minimum: 0
                    maximum: 100
                    increment: 5
                    unit: "%"
                    enabled: studio.options.decoration !== "none"
                    divider: false
                    onSettled: amount => studio.theme.setOption("decorationStrength", amount)
                }
            }
        }

        Section {
            Heading { text: "4. 촉감 다듬기" }
            Group {
                theme: studio.theme
                AdjustRow {
                    theme: studio.theme
                    title: "둥근 정도"
                    keyName: "surfaceRoundness"
                    value: studio.options.surfaceRoundness
                    minimum: 12
                    maximum: 40
                    increment: 2
                    unit: "px"
                    onSettled: amount => studio.theme.setOption("surfaceRoundness", amount)
                }
                AdjustRow {
                    theme: studio.theme
                    title: "광택"
                    keyName: "glossStrength"
                    value: studio.options.glossStrength
                    minimum: 0
                    maximum: 100
                    increment: 5
                    unit: "%"
                    onSettled: amount => studio.theme.setOption("glossStrength", amount)
                }
                AdjustRow {
                    theme: studio.theme
                    title: "질감 농도"
                    keyName: "textureStrength"
                    value: studio.options.textureStrength
                    minimum: 0
                    maximum: 100
                    increment: 5
                    unit: "%"
                    onSettled: amount => studio.theme.setOption("textureStrength", amount)
                }
                AdjustRow {
                    theme: studio.theme
                    title: "그림자"
                    keyName: "shadowStrength"
                    value: studio.options.shadowStrength
                    minimum: 0
                    maximum: 100
                    increment: 5
                    unit: "%"
                    divider: false
                    onSettled: amount => studio.theme.setOption("shadowStrength", amount)
                }
            }
            Caption { text: "부드러운 볼륨, 얇은 유리, 보송한 종이를 취향에 맞게 조절하세요." }
        }
    }
}
