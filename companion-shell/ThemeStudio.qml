pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "AppearanceColors.js" as AppearanceColors

ColumnLayout {
    id: studio
    objectName: "themeStudio"
    required property var theme
    property bool blurAvailable: false
    readonly property var options: theme.editingOptions
    property string mode: "recipes"
    property string recipeFilter: "all"
    property int galleryLimit: 8
    readonly property var galleryCategories: [{id: "all", name: "모두"}]
        .concat(theme.categoryCatalog).concat([{id: "favorites", name: "♥ 즐겨찾기"}])
    // Stable scalar dependencies avoid rebuilding every recipe card on a slider
    // edit or on the pending -> saved transition of an unrelated setting.
    readonly property string favoriteThemeKey: (options.favoriteThemes || []).join("|")
    readonly property var filteredRecipes: {
        if (recipeFilter === "all") return theme.themeRecipes;
        if (recipeFilter === "favorites") {
            const favorites = favoriteThemeKey.split("|");
            return theme.themeRecipes.filter(recipe => favorites.indexOf(recipe.id) >= 0);
        }
        return theme.themeRecipes.filter(recipe => recipe.category === recipeFilter);
    }
    readonly property var displayedRecipes: filteredRecipes.length > galleryLimit ? filteredRecipes.slice(0, galleryLimit) : filteredRecipes
    readonly property bool saving: !!theme.pendingOptions || !!theme.queuedOptions
    readonly property bool hasTranslucentSurface: [options.material].concat(Object.values(options.surfaceMaterials || {}))
        .some(material => material === "glass" || material === "translucent")
    signal openProfiles()
    property string observedAccent: ""
    property string observedTint: ""
    property bool colorComparisonOpen: false
    readonly property string colorMode: ["palette", "accent", "custom"].includes(options.colorMode) ? options.colorMode
        : options.customColorsEnabled ? "custom" : options.accentMode === "custom" ? "accent" : "palette"
    readonly property string draftAccent: AppearanceColors.normalizeHex(accentField.text)
    readonly property string draftTint: AppearanceColors.normalizeHex(tintField.text)
    readonly property bool validColorDraft: !!draftAccent && (colorMode === "accent" || !!draftTint)
    readonly property var draftColorOptions: {
        const edited = draftAccent && (draftAccent !== AppearanceColors.normalizeHex(options.customAccent)
            || draftTint && draftTint !== AppearanceColors.normalizeHex(options.customTint));
        const mode = colorMode === "palette" && !!edited ? "custom" : colorMode;
        return Object.assign({}, options, {
            colorMode: mode,
            customAccent: draftAccent || options.customAccent,
            customTint: draftTint || options.customTint,
            customColorsEnabled: mode === "custom",
            accentMode: mode === "palette" ? "palette" : "custom"
        });
    }
    spacing: 18
    onRecipeFilterChanged: galleryLimit = 8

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
        if (!validColorDraft) return false;
        return colorMode === "accent"
            ? theme.setOptions({colorMode: "accent", customAccent: draftAccent})
            : theme.setOptions({colorMode: "custom", customAccent: draftAccent, customTint: draftTint});
    }
    function chooseColorMode(value) {
        return theme.setOption("colorMode", value);
    }
    function chooseAccent(value) {
        const color = AppearanceColors.normalizeHex(value);
        if (!color) return false;
        accentField.text = color.toUpperCase();
        return theme.setOptions({colorMode: colorMode === "custom" ? "custom" : "accent", customAccent: color});
    }
    function focusCurrentFilter() {
        const index = galleryCategories.findIndex(category => category.id === recipeFilter);
        const button = filterRepeater.itemAt(index);
        if (button) button.forceActiveFocus(Qt.TabFocusReason);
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
        // Keep the complete input so an eight-digit colour is not silently
        // truncated into a different, valid six-digit colour.
        maximumLength: 32
        selectByMouse: true
        inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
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
                Caption { text: "완성된 테마 하나만 골라도 돼요. 더 꾸미고 싶을 때 색, 촉감, 반짝임을 섞어 보세요." }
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

    Caption {
        objectName: "themeScopeNote"
        text: "이 공방은 앱 바·상단 표시·마시멜로 화면을 꾸밉니다. 일반 앱 안쪽과 시스템 전역 테마는 적용 범위가 달라요."
    }

    GridLayout {
        id: surpriseActions
        Layout.fillWidth: true
        columns: width >= 540 ? 3 : width >= 260 ? 2 : 1
        columnSpacing: 8
        rowSpacing: 8
        TouchButton {
            objectName: "shuffleTheme"
            theme: studio.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            text: "깜짝 조합 뽑기"
            label: "색과 재질, 토핑, 효과를 무작위로 조합하기"
            onClicked: if (studio.theme.shuffleTheme(false)) studio.syncColorFields(true)
        }
        TouchButton {
            objectName: "shuffleThemeKeepColors"
            theme: studio.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            text: "색 유지하고 섞기"
            label: "현재 색을 유지하고 재질, 토핑, 효과를 무작위로 조합하기"
            onClicked: if (studio.theme.shuffleTheme(true)) studio.syncColorFields(true)
        }
        TouchButton {
            objectName: "undoTheme"
            theme: studio.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.columnSpan: surpriseActions.columns === 2 ? 2 : 1
            text: "직전 조합 되돌리기"
            enabled: studio.theme.canUndoTheme === true
            onClicked: if (studio.theme.undoThemeChange()) studio.syncColorFields(true)
        }
    }
    Caption {
        objectName: "themeSaveStatus"
        visible: studio.saving || studio.theme.settingsMessage !== ""
        text: studio.saving ? "미리 보는 조합을 저장하고 있어요. 저장이 끝나면 화면에도 적용됩니다."
                            : studio.theme.settingsMessage
        Accessible.name: text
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

    Caption {
        objectName: "themeModeHelp"
        text: studio.mode === "recipes"
            ? "마음에 드는 카드를 누르면 저장 후 적용됩니다. 하트는 즐겨찾기에만 담아요."
            : "색·재질·토핑을 하나씩 바꾸는 공방입니다. 지금 조합을 저장하거나 직전 조합으로 돌아갈 수 있어요."
    }

    ColumnLayout {
        visible: studio.mode === "recipes"
        Layout.fillWidth: true
        spacing: 12
        Caption { text: "디저트 가게, 포근한 방, 작은 공방까지. 좋아하는 테마에는 하트를 남겨 보세요." }
        GridLayout {
            objectName: "recipeFilter"
            Layout.fillWidth: true
            columns: width >= 600 ? 6 : 3
            columnSpacing: 6
            rowSpacing: 6
            Repeater {
                id: filterRepeater
                model: studio.galleryCategories
                Button {
                    id: category
                    required property var modelData
                    readonly property bool selected: studio.recipeFilter === modelData.id
                    objectName: "recipeFilter_" + modelData.id
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    implicitHeight: 48
                    padding: 6
                    focusPolicy: Qt.StrongFocus
                    Accessible.role: Accessible.RadioButton
                    Accessible.name: modelData.name + " 테마"
                    Accessible.checkable: true
                    Accessible.checked: selected
                    onClicked: studio.recipeFilter = modelData.id
                    background: Rectangle {
                        radius: 16
                        color: category.down ? studio.theme.pressed
                            : category.selected ? studio.theme.tint : category.hovered ? studio.theme.hover : studio.theme.card
                        border.width: category.visualFocus ? 2 : 1
                        border.color: category.selected || category.visualFocus ? studio.theme.berry : studio.theme.stroke
                    }
                    contentItem: Text {
                        text: category.modelData.name
                        textFormat: Text.PlainText
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        elide: Text.ElideRight
                        font.family: studio.theme.fontFamily
                        font.pixelSize: 13
                        color: studio.theme.ink
                    }
                }
            }
        }
        Caption {
            objectName: "themeGalleryCount"
            text: studio.filteredRecipes.length > 0
                ? studio.filteredRecipes.length + "가지 중 " + studio.displayedRecipes.length + "가지"
                : "아직 남겨 둔 테마가 없어요. 테마 카드의 하트로 모아 보세요."
        }
        GridLayout {
            Layout.fillWidth: true
            columns: width >= 630 ? 3 : width >= 360 ? 2 : 1
            columnSpacing: 10
            rowSpacing: 10
            Repeater {
                model: studio.displayedRecipes
                ThemeRecipeCard {
                    required property var modelData
                    theme: studio.theme
                    recipe: modelData
                    chosen: studio.theme.activeThemeRecipe === modelData.id
                    favorite: (studio.options.favoriteThemes || []).indexOf(modelData.id) >= 0
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    onClicked: { studio.theme.applyThemeRecipe(modelData.id); studio.syncColorFields(true); }
                    onFavoriteRequested: {
                        const removingVisible = studio.recipeFilter === "favorites" && favorite;
                        studio.theme.toggleFavoriteTheme(modelData.id);
                        if (removingVisible) Qt.callLater(studio.focusCurrentFilter);
                    }
                }
            }
        }
        TouchButton {
            objectName: "moreThemes"
            visible: studio.filteredRecipes.length > studio.displayedRecipes.length
            theme: studio.theme
            Layout.fillWidth: true
            text: "테마 더 보기 · " + (studio.filteredRecipes.length - studio.displayedRecipes.length) + "가지 남음"
            onClicked: studio.galleryLimit += 8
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
            Segmented {
                objectName: "themeColorMode"
                theme: studio.theme
                Layout.fillWidth: true
                label: "사용자 색상 범위"
                options: [["palette", "기본색"], ["accent", "강조색만"], ["custom", "강조+바탕"]]
                current: studio.colorMode
                onChosen: value => studio.chooseColorMode(value)
            }
            Caption {
                text: studio.colorMode === "accent" ? "바탕 팔레트는 유지하고 강조색과 선택 표시만 바꿉니다."
                    : studio.colorMode === "custom" ? "강조색과 바탕 물감을 함께 섞어 나만의 분위기를 만듭니다."
                    : "바탕 팔레트의 색을 사용합니다. 아래 두 색을 입력해 적용하면 함께 섞을 수 있어요."
            }
            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 10
                rowSpacing: 6
                Caption { text: "강조색" }
                Caption { text: studio.colorMode === "accent" ? "바탕 물감 · 팔레트 유지" : "바탕 물감" }
                ColorField {
                    id: accentField
                    objectName: "customAccentField"
                    placeholderText: "#A34F70"
                    Accessible.name: "사용자 강조색 6자리 HEX"
                    Accessible.description: "# 뒤에 여섯 자리 16진수를 입력하세요. 앞뒤 공백은 제거합니다."
                }
                ColorField {
                    id: tintField
                    objectName: "customTintField"
                    placeholderText: "#F5CEDB"
                    enabled: studio.colorMode !== "accent"
                    opacity: enabled ? 1 : 0.5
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
                    color: studio.draftAccent || studio.theme.card
                    border.width: 1
                    border.color: studio.theme.stroke
                }
                Rectangle {
                    width: 28
                    height: 28
                    radius: 10
                    color: studio.colorMode === "accent" ? livePreview.sampleTheme.tint : studio.draftTint || studio.theme.card
                    border.width: 1
                    border.color: studio.theme.stroke
                }
                TouchButton {
                    objectName: "applyCustomColors"
                    theme: studio.theme
                    Layout.fillWidth: true
                    text: studio.colorMode === "accent" ? "강조색 적용" : "이 색으로 섞기"
                    enabled: studio.validColorDraft
                    onClicked: studio.applyColors()
                }
            }
            Caption {
                objectName: "themeColorValidation"
                text: !studio.validColorDraft
                    ? "# 뒤에 6자리 색상 코드를 입력해 주세요. 예: #F5CEDB"
                    : "밝은 화면과 밤 화면에서 글자가 잘 보이도록 색의 밝기를 조절합니다. 지원 앱에는 바탕 팔레트를 사용합니다."
            }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 330 ? 6 : 3
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: [
                        {color: "#B34F70", name: "장미"}, {color: "#3978BA", name: "바다"},
                        {color: "#428966", name: "숲"}, {color: "#8B65B8", name: "포도"},
                        {color: "#D38A31", name: "노을"}, {color: "#626B78", name: "흑연"}
                    ]
                    Button {
                        id: accentSwatch
                        required property var modelData
                        readonly property bool selected: studio.colorMode !== "palette"
                            && AppearanceColors.normalizeHex(studio.options.customAccent) === AppearanceColors.normalizeHex(modelData.color)
                        objectName: "themeAccentSwatch_" + modelData.name
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: 48
                        focusPolicy: Qt.StrongFocus
                        Accessible.role: Accessible.RadioButton
                        Accessible.name: modelData.name + " 강조색"
                        Accessible.checkable: true
                        Accessible.checked: selected
                        onClicked: studio.chooseAccent(modelData.color)
                        ToolTip.visible: hovered || visualFocus
                        ToolTip.text: modelData.name
                        background: Rectangle {
                            radius: 14
                            color: accentSwatch.down ? studio.theme.pressed : accentSwatch.hovered ? studio.theme.hover : studio.theme.card
                            border.width: accentSwatch.visualFocus || accentSwatch.selected ? 2 : 1
                            border.color: accentSwatch.visualFocus || accentSwatch.selected ? studio.theme.berry : studio.theme.stroke
                        }
                        contentItem: Item {
                            Rectangle {
                                anchors.centerIn: parent
                                width: 24
                                height: 24
                                radius: 12
                                color: accentSwatch.modelData.color
                            }
                        }
                    }
                }
            }
            TouchButton {
                objectName: "themeColorPreviewToggle"
                theme: studio.theme
                Layout.fillWidth: true
                text: studio.colorComparisonOpen ? "낮·밤 미리보기 접기" : "낮·밤 색 비교하기"
                Accessible.checkable: true
                Accessible.checked: studio.colorComparisonOpen
                onClicked: studio.colorComparisonOpen = !studio.colorComparisonOpen
            }
            Loader {
                Layout.fillWidth: true
                active: studio.colorComparisonOpen
                visible: active
                sourceComponent: ColumnLayout {
                    spacing: 8
                    Caption { text: "입력 중인 색을 미리 봅니다. 적용을 누르기 전에는 저장하지 않습니다." }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: width >= 360 && studio.theme.darkPalettes ? 2 : 1
                        columnSpacing: 10
                        rowSpacing: 10
                        AccentPreview {
                            objectName: "themeLightColorPreview"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 1
                            theme: studio.theme
                            samplePalette: studio.theme.lightPalettes[studio.options.flavour]
                            themeOptions: studio.draftColorOptions
                            title: "밝은 화면"
                            dark: false
                            seed: studio.draftAccent || studio.options.customAccent
                            custom: studio.draftColorOptions.colorMode !== "palette"
                            cornerRadius: studio.options.surfaceRoundness
                        }
                        AccentPreview {
                            objectName: "themeDarkColorPreview"
                            visible: studio.theme.darkPalettes !== null
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 1
                            theme: studio.theme
                            samplePalette: (studio.theme.darkPalettes || studio.theme.lightPalettes)[studio.options.flavour]
                            themeOptions: studio.draftColorOptions
                            title: "어두운 화면"
                            dark: true
                            seed: studio.draftAccent || studio.options.customAccent
                            custom: studio.draftColorOptions.colorMode !== "palette"
                            cornerRadius: studio.options.surfaceRoundness
                        }
                    }
                    Caption { text: "설정한 재질과 부위별 표면까지 포함한 글자 대비입니다. 반투명 표면은 배경에 따라 달라질 수 있어요." }
                }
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
                                effectLayersOverride: []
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
                visible: studio.hasTranslucentSurface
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
                visible: studio.hasTranslucentSurface && !studio.blurAvailable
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
                        readonly property string mark: ({none: "—", sparkles: "✦", pearls: "●", sprinkles: "╱", hearts: "♥",
                            bows: "🎀", flowers: "✿", moons: "☾", cherries: "🍒", paws: "🐾"})[modelData.id] || "✦"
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

        ThemeEffectsSettings {
            theme: studio.theme
            previewTheme: livePreview.sampleTheme
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
        }

        Section {
            Heading { text: "5. 촉감 다듬기" }
            Group {
                theme: studio.theme
                AdjustRow {
                    theme: studio.theme
                    title: "둥근 정도"
                    keyName: "surfaceRoundness"
                    value: studio.options.surfaceRoundness
                    minimum: 8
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
        ThemeRoleSettings {
            theme: studio.theme
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
        }
    }
}
