pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "AppearanceColors.js" as AppearanceColors
import "ThemeCatalog.js" as ThemeCatalog
import "SettingsSchema.js" as SettingsSchema
import "ThemeDraft.js" as ThemeDraft
import "PreviewPolicy.js" as PreviewPolicy
import "motion.js" as Motion

ColumnLayout {
    id: studio
    objectName: "themeStudio"
    required property var theme
    property bool blurAvailable: false
    readonly property var options: theme.editingOptions
    property string mode: "recipes"
    // The recipe gallery does not need a second catalogue of live material
    // specimens. Keep them after the first visit so tab changes stay cheap.
    property bool mixVisited: false
    onModeChanged: if (mode === "mix") mixVisited = true
    property string recipeFilter: "all"
    property string recipeScope: "all"
    property string recipeMaterialTarget: "global"
    property string recipeOpticalTarget: "global"
    readonly property bool opticalScope: !!ThemeCatalog.opticalRecipeKey(recipeScope)
    readonly property string recipeTarget: recipeScope === "material" ? recipeMaterialTarget
        : opticalScope ? recipeOpticalTarget : "global"
    readonly property var recipeDraft: theme.themeComposition.draft
    readonly property var draftApplying: theme.themeComposition.applying
    readonly property var draftUndoStack: theme.themeComposition.undo
    readonly property var draftRedoStack: theme.themeComposition.redo
    property bool draftReviewOpen: false
    property bool readabilityOpen: false
    readonly property var draftReview: draftReviewOpen && composing
        ? ThemeDraft.review(recipeDraft,recipeSource) : []
    readonly property bool composing: recipeDraft !== null
    readonly property var detailOptions: composing ? recipeOptions : options
    readonly property var editingPreview: composing && draftBoard.item ? draftBoard.item.preview : livePreview
    // Private edits do not propagate into gallery matching or draft planning.
    readonly property string recipeSourceKey: JSON.stringify(ThemeCatalog.previewContext(options))
    readonly property var recipeSource: JSON.parse(recipeSourceKey)
    readonly property var recipeDraftPlan: recipeDraft === null ? ({patch:{}, conflicts:[], count:0})
        : ThemeCatalog.draftPlan(recipeDraft, recipeSource)
    readonly property var recipeOptions: recipeDraft === null ? recipeSource
        : Object.assign({}, recipeSource, recipeDraftPlan.patch)
    readonly property string matchedRecipe: ThemeCatalog.matchRecipe(recipeOptions)
    readonly property string recipePreviewKey: JSON.stringify(ThemeCatalog.previewContext(recipeOptions, recipeScope, recipeTarget))
    readonly property var recipePreviewBase: JSON.parse(recipePreviewKey)
    readonly property string recipeParentScope: ThemeCatalog.recipeParentScope(recipeScope)
    readonly property var recipeSubscopeOptions: ThemeCatalog.recipeScopeOptions(recipeParentScope)
    readonly property var currentScope: ThemeCatalog.recipeScopeInfo(recipeScope)
    readonly property string recipeQuery: recipeSearch ? recipeSearch.text : ""
    property int galleryLimit: 8
    readonly property var galleryCategories: [{id: "all", name: "모두"}]
        .concat(theme.categoryCatalog).concat([{id: "favorites", name: "즐겨찾기"}])
    // Stable scalar dependencies avoid rebuilding every recipe card on a slider
    // edit or on the pending -> saved transition of an unrelated setting.
    readonly property string favoriteThemeKey: (options.favoriteThemes || []).join("|")
    readonly property var categoryRecipes: {
        if (recipeFilter === "all") return theme.themeRecipes;
        if (recipeFilter === "favorites") {
            const favorites = favoriteThemeKey.split("|");
            return theme.themeRecipes.filter(recipe => favorites.indexOf(recipe.id) >= 0);
        }
        return theme.themeRecipes.filter(recipe => recipe.category === recipeFilter);
    }
    readonly property var filteredRecipes: ThemeCatalog.searchRecipes(categoryRecipes, recipeQuery)
    readonly property var displayedRecipes: filteredRecipes.length > galleryLimit ? filteredRecipes.slice(0, galleryLimit) : filteredRecipes
    readonly property bool hasTranslucentSurface: !detailOptions.reduceTransparency && [detailOptions.material].concat(Object.values(detailOptions.surfaceMaterials || {}))
        .some(material => material === "glass" || material === "translucent")
    property bool pairingOpen: false
    property string pairingPreview: "recommended"
    readonly property var motionPair: ThemeCatalog.motionPair(recipeOptions)
    readonly property string draftMotionKey: composing && pairingOpen
        ? JSON.stringify(PreviewPolicy.motionSpecimenOptions(recipeOptions,options)) : ""
    readonly property var pairingSample: editingPreview.sampleTheme
    readonly property string specimenDessert: pairingPreview === "current" ? theme.motionDessert : motionPair.dessert
    readonly property bool pairPending: options.motionDessert !== theme.motionDessert
    function dessertLabel(id) {
        const entry = Motion.desserts.find(item => item.id === id);
        return entry ? entry.label : id;
    }
    function applyMotionPair() {
        // Only the dessert modifier changes; user timing, custom curves,
        // reduced motion, sound preferences and the appearance remain intact.
        if (!pairingOpen || composing || !theme.settingsWritable || theme.savingSettings
                || options.motionDessert === motionPair.dessert) return false;
        return theme.applyDessert(motionPair.dessert);
    }
    property bool saveOpen: false
    property bool hexOpen: false
    property string saveLookSource: "current"
    property string pendingLookName: ""
    readonly property bool canSaveLook: options.customProfiles.length < 8
    readonly property bool canSaveLookSource: saveLookSource === "current"
        || (composing && recipeDraftPlan.count > 0 && recipeDraftPlan.conflicts.length === 0 && draftApplying === null)
    readonly property bool canSubmitLook: canSaveLook && canSaveLookSource
        && theme.settingsWritable && !theme.savingSettings && pendingLookName === ""
    function finishLookSave() {
        if (!pendingLookName || !theme.customProfiles.some(profile => profile.name === pendingLookName)) return;
        pendingLookName = "";
        const restoreFocus = lookName.activeFocus || inlineSave.activeFocus;
        lookName.clear();
        saveOpen = false;
        if (restoreFocus) saveButton.forceActiveFocus(Qt.OtherFocusReason);
    }
    function saveLook() {
        const name = lookName.text.trim();
        if (!canSubmitLook || !name) return;
        pendingLookName = name;
        if (!theme.saveProfile(name, saveLookSource === "draft")) {
            pendingLookName = "";
            return;
        }
        finishLookSave();
    }
    Connections {
        target: studio.theme
        function onSettingsCommitted() { studio.finishLookSave(); }
        function onSettingsSaveFailed() {
            // A failed disk write keeps both the user's name and the draft.
            studio.pendingLookName = "";
        }
    }
    property string observedAccent: ""
    property string observedTint: ""
    property string observedPress: ""
    property bool colorComparisonOpen: false
    readonly property string colorMode: ["palette", "accent", "custom"].includes(detailOptions.colorMode) ? detailOptions.colorMode
        : detailOptions.customColorsEnabled ? "custom" : detailOptions.accentMode === "custom" ? "accent" : "palette"
    readonly property var accentField: mixer.item ? mixer.item.accentInput : null
    readonly property var tintField: mixer.item ? mixer.item.tintInput : null
    readonly property var pressField: mixer.item ? mixer.item.pressInput : null
    readonly property string draftAccent: AppearanceColors.normalizeHex(accentField ? accentField.text : detailOptions.customAccent)
    readonly property string draftTint: AppearanceColors.normalizeHex(tintField ? tintField.text : detailOptions.customTint)
    readonly property bool validColorDraft: !!draftAccent && (colorMode === "accent" || !!draftTint)
    readonly property var draftColorOptions: {
        const edited = draftAccent && (draftAccent !== AppearanceColors.normalizeHex(detailOptions.customAccent)
            || draftTint && draftTint !== AppearanceColors.normalizeHex(detailOptions.customTint));
        const mode = colorMode === "palette" && !!edited ? "custom" : colorMode;
        return Object.assign({}, detailOptions, {
            colorMode: mode,
            customAccent: draftAccent || detailOptions.customAccent,
            customTint: draftTint || detailOptions.customTint,
            customColorsEnabled: mode === "custom",
            accentMode: mode === "palette" ? "palette" : "custom"
        });
    }
    spacing: 16
    onRecipeFilterChanged: galleryLimit = 8
    onRecipeQueryChanged: galleryLimit = 8

    function beginRecipeDraft() {
        return theme.beginThemeComposition();
    }
    function discardRecipeDraft() {
        if (!theme.discardThemeComposition()) return false;
        draftReviewOpen = false;
        syncColorFields(true);
        Qt.callLater(() => { if (draftStart.visible) draftStart.forceActiveFocus(Qt.OtherFocusReason); });
        return true;
    }
    function recordDraft(next) {
        const accepted = theme.recordThemeComposition(next);
        if (accepted) syncColorFields(false);
        return accepted;
    }
    function stepDraft(redo) {
        const accepted = theme.stepThemeComposition(redo);
        if (accepted) syncColorFields(true);
        return accepted;
    }
    function resolveDraftConflicts(keepStaged) {
        const accepted = theme.resolveThemeComposition(keepStaged);
        if (accepted) syncColorFields(true);
        return accepted;
    }
    function resetDraftGroup(id) {
        return recordDraft(ThemeDraft.resetGroup(recipeDraft,options,id));
    }
    function editAppearance(values) {
        if (draftApplying !== null) return false;
        if (!composing) return theme.setOptions(values);
        return recordDraft(ThemeDraft.stage(recipeDraft,options,values));
    }
    function editOption(key,value) {
        const patch = {};
        patch[key] = value;
        return editAppearance(patch);
    }
    function editRole(role,value) {
        if (!ThemeCatalog.surfaceRoles.includes(role)) return false;
        if (!composing) return theme.setSurfaceMaterial(role,value);
        const materials = Object.assign({},detailOptions.surfaceMaterials);
        materials[role] = value;
        return editOption("surfaceMaterials",materials);
    }
    function pickRecipe(id, scope, role) {
        if (draftApplying !== null) return false;
        if (recipeDraft === null) {
            const accepted = theme.applyThemeRecipe(id, scope, role);
            if (accepted) syncColorFields(true);
            return accepted;
        }
        return recordDraft(ThemeCatalog.stageRecipe(recipeDraft, options, id, scope, role));
    }
    function shuffleRecipe(keepColors) {
        if (draftApplying !== null) return false;
        if (recipeDraft === null) {
            const accepted = theme.shuffleTheme(keepColors);
            if (accepted) syncColorFields(true);
            return accepted;
        }
        const patch = ThemeCatalog.surprise(recipeOptions, Math.floor(Math.random() * 4294967296), keepColors);
        return recordDraft(ThemeCatalog.stageAppearance(recipeDraft, options, patch));
    }
    function applyRecipeDraft() {
        return theme.commitThemeComposition();
    }
    // Another editor can apply or discard this shared workspace. Do not
    // steal focus from that editor when this instance observes completion.
    onComposingChanged: if (!composing) {
        draftReviewOpen = false;
        syncColorFields(true);
    }
    function catalogueName(catalogue, value) {
        for (const item of catalogue) if (item.id === value) return item.name;
        return value;
    }
    // The untouched default look is not a custom mix; say so instead of "나만의 조합".
    function lookKey(values) {
        const look = ThemeCatalog.appearance(values);
        // Colours typed earlier do not count while the palette's own colours are used.
        if (look.colorMode === "palette") { delete look.customAccent; delete look.customTint; }
        // Fresh installs start at 24px; settings migrated from schema 2 keep their 16px.
        if (look.pressColorMode === "auto") delete look.customPressColor;
        delete look.surfaceRadius;
        delete look.surfaceRoundness;
        return JSON.stringify(look);
    }
    readonly property string defaultLookKey: lookKey(SettingsSchema.normalize({}, {travel: 16, displayRadius: 20}))
    readonly property bool defaultLook: lookKey(options) === defaultLookKey && [16, 24].includes(options.surfaceRoundness)
    readonly property string selectionName: theme.activeThemeRecipe
        ? catalogueName(theme.themeRecipes, theme.activeThemeRecipe) : defaultLook ? "기본" : "나만의 조합"
    readonly property string selectionDetail: [catalogueName(theme.materialCatalog, options.material)]
        .concat(options.decoration && options.decoration !== "none" ? [catalogueName(theme.decorationCatalog, options.decoration)] : [])
        .concat((options.effectLayers || []).map(layer => catalogueName(theme.effectCatalog, layer)))
        .join(" · ")
    readonly property real controlRadius: ThemeCatalog.controlRadius(theme)
    // Keep unsaved input while moving between fields and the apply button.
    // External recipes/imports and failed writes synchronize the fields again.
    function syncColorFields(force) {
        if (!accentField || !tintField || !detailOptions) return;
        if (force || observedAccent !== detailOptions.customAccent) {
            observedAccent = detailOptions.customAccent;
            accentField.text = observedAccent;
        }
        if (force || observedTint !== detailOptions.customTint) {
            observedTint = detailOptions.customTint;
            tintField.text = observedTint;
        }
        if (pressField && (force || observedPress !== detailOptions.customPressColor)) {
            observedPress = detailOptions.customPressColor;
            pressField.text = observedPress;
        }
    }
    onDetailOptionsChanged: syncColorFields(false)
    Component.onCompleted: syncColorFields(true)
    function applyColors() {
        if (!validColorDraft) return false;
        return colorMode === "accent"
            ? editAppearance({colorMode: "accent", customAccent: draftAccent})
            : editAppearance({colorMode: "custom", customAccent: draftAccent, customTint: draftTint});
    }
    function chooseColorMode(value) {
        return editOption("colorMode", value);
    }
    function chooseAccent(value) {
        const color = AppearanceColors.normalizeHex(value);
        if (!color) return false;
        if (accentField) accentField.text = color.toUpperCase();
        return editAppearance({colorMode: colorMode === "custom" ? "custom" : "accent", customAccent: color});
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
        Layout.preferredWidth: 1
        Layout.alignment: Qt.AlignTop
        spacing: 10
    }
    // Keep the content mounted while its visible height and pose settle.
    component RevealPanel: Item {
        id: panel
        required property var theme
        required property bool expanded
        default property alias content: body.data
        property alias spacing: body.spacing
        readonly property alias transition: pose
        readonly property real effectOpacity: body.opacity
        Layout.fillWidth: true
        implicitHeight: body.implicitHeight * progress
        readonly property real progress: pose.progress
        visible: pose.paintVisible
        enabled: expanded
        clip: true

        MotionStyle { id: panelMotion; theme: panel.theme; channel: "controls" }
        DisclosureMotion {
            id: pose
            style: panelMotion
            shown: panel.expanded
            direction: 1
        }
        ColumnLayout {
            id: body
            width: panel.width
            height: implicitHeight
            transformOrigin: Item.Top
            scale: pose.paintScale
            opacity: pose.paintOpacity
            transform: Translate { y: pose.paintY }
        }
    }
    component StudioField: TextField {
        Layout.fillWidth: true
        implicitHeight: 52
        leftPadding: 14
        rightPadding: 12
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
            radius: studio.controlRadius
            color: studio.theme.card
            border.width: parent.activeFocus ? 2 : 1
            border.color: parent.activeFocus ? studio.theme.berry : studio.theme.stroke
        }
        property var submit: studio.applyColors
        onAccepted: submit()
    }

    component ColorSwatches: GridLayout {
        id: swatches
        property bool tint: false
        property bool press: false
        Layout.fillWidth: true
        columns: width >= 440 ? 6 : 3
        columnSpacing: 8
        rowSpacing: 8
        Repeater {
            model: swatches.tint ? [
                {color: "#F5CEDB", name: "장밋빛"}, {color: "#D5E9FC", name: "하늘"},
                {color: "#D4EEDF", name: "민트"}, {color: "#E8DCF8", name: "라벤더"},
                {color: "#FCE5C8", name: "살구"}, {color: "#E4E7ED", name: "안개"}
            ] : [
                {color: "#B34F70", name: "장미"}, {color: "#3978BA", name: "바다"},
                {color: "#428966", name: "숲"}, {color: "#8B65B8", name: "포도"},
                {color: "#D38A31", name: "노을"}, {color: "#626B78", name: "흑연"}
            ]
            Button {
                id: accentSwatch
                required property var modelData
                readonly property bool selected: swatches.press ? studio.detailOptions.customPressColor === modelData.color : studio.colorMode !== "palette"
                    && AppearanceColors.normalizeHex(swatches.tint ? studio.detailOptions.customTint : studio.detailOptions.customAccent)
                        === AppearanceColors.normalizeHex(modelData.color)
                objectName: (swatches.press ? "themePressSwatch_" : swatches.tint ? "themeTintSwatch_" : "themeAccentSwatch_") + modelData.name
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                implicitHeight: 48
                leftPadding: 8
                rightPadding: 8
                focusPolicy: Qt.StrongFocus
                Accessible.role: Accessible.RadioButton
                Accessible.name: modelData.name + (swatches.press ? " 눌림 색" : swatches.tint ? " 바탕색" : " 강조색")
                Accessible.checkable: true
                Accessible.checked: selected
                onClicked: {
                    if (swatches.press) studio.editOption("customPressColor", modelData.color);
                    else if (swatches.tint) {
                        studio.tintField.text = modelData.color;
                        studio.editAppearance({colorMode: "custom", customTint: modelData.color});
                    } else studio.chooseAccent(modelData.color);
                }
                ToolTip.visible: hovered || visualFocus
                ToolTip.text: modelData.name
                background: Rectangle {
                    radius: studio.controlRadius
                    color: accentSwatch.down ? studio.theme.pressed : accentSwatch.hovered ? studio.theme.hover : studio.theme.card
                    border.width: accentSwatch.visualFocus || accentSwatch.selected ? 2 : 1
                    border.color: accentSwatch.visualFocus || accentSwatch.selected ? studio.theme.berry : studio.theme.stroke
                }
                contentItem: RowLayout {
                    spacing: 6
                    Rectangle {
                        Layout.preferredWidth: 14
                        Layout.preferredHeight: 14
                        radius: 7
                        color: accentSwatch.modelData.color
                    }
                    Text {
                        Layout.fillWidth: true
                        text: accentSwatch.modelData.name
                        elide: Text.ElideRight
                        color: studio.theme.ink
                        font.family: studio.theme.fontFamily
                        font.pixelSize: studio.theme.typeScale.caption
                    }
                }
            }
        }
    }

    Item {
        Layout.fillWidth: true
        implicitHeight: hero.implicitHeight
        GridLayout {
            id: hero
            anchors.fill: parent
            columns: width >= 540 ? 2 : 1
            columnSpacing: 16
            rowSpacing: 12
            ThemePreview {
                id: livePreview
                objectName: "liveThemePreview"
                theme: studio.theme
                values: studio.options
                motionSpecimen: studio.pairingOpen && studio.visible && !studio.composing
                specimenDessert: studio.composing ? "" : studio.specimenDessert
                Layout.fillWidth: true
                Layout.preferredWidth: 260
                Layout.preferredHeight: 152
                Layout.alignment: Qt.AlignTop
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: 270
                spacing: 10
                Heading {
                    objectName: "activeThemeName"
                    text: studio.selectionName
                    font.pixelSize: 20
                }
                Caption {
                    objectName: "activeThemeDetail"
                    text: studio.selectionDetail
                }
                Segmented {
                    objectName: "appearanceMode"
                    theme: studio.theme
                    Layout.fillWidth: true
                    label: "화면 모드"
                    options: [["system", "시스템"], ["light", "밝게"], ["dark", "어둡게"], ["evening", "저녁에"]]
                    current: studio.options.appearanceMode
                    onChosen: value => studio.theme.setOption("appearanceMode", value)
                }
                Group {
                    theme: studio.theme
                    visible: studio.options.appearanceMode === "evening"
                    AdjustRow {
                        theme: studio.theme
                        title: "시작"
                        keyName: "nightStartHour"
                        value: studio.options.nightStartHour
                        minimum: 0
                        maximum: 23
                        increment: 1
                        unit: "시"
                        onSettled: amount => studio.theme.setOption("nightStartHour", amount)
                    }
                    AdjustRow {
                        theme: studio.theme
                        title: "끝"
                        keyName: "nightEndHour"
                        value: studio.options.nightEndHour
                        minimum: 0
                        maximum: 23
                        increment: 1
                        unit: "시"
                        divider: false
                        onSettled: amount => studio.theme.setOption("nightEndHour", amount)
                    }
                }
                Caption {
                    objectName: "eveningHoursNote"
                    visible: studio.options.appearanceMode === "evening" && studio.options.nightStartHour === studio.options.nightEndHour
                    text: "시작·끝이 같으면 늘 밝게"
                    color: studio.theme.berry
                }
                Caption {
                    visible: studio.theme.requestedDark === true && !studio.theme.isDark
                    text: "어두운 색상을 읽지 못해 밝게 표시"
                    color: studio.theme.berry
                }
                GridLayout {
                    id: heroActions
                    objectName: "themeHeroActions"
                    Layout.fillWidth: true
                    columnSpacing: 8
                    rowSpacing: 8
                    // Allocate by the actual font rather than splitting the row equally.
                    readonly property real undoWidth: Math.max(48, Math.ceil(undoMetrics.advanceWidth) + 28)
                    readonly property real saveWidth: saveButton.implicitWidth
                    columns: width >= undoWidth + saveWidth + columnSpacing ? 2 : 1
                    TextMetrics {
                        id: undoMetrics
                        text: undoButton.fullLabel
                        font.family: studio.theme.fontFamily
                        font.variableAxes: studio.theme.fontAxes(Font.DemiBold)
                        font.pixelSize: studio.theme.typeScale.control
                        font.weight: Font.DemiBold
                    }
                    TouchButton {
                        id: undoButton
                        objectName: "undoTheme"
                        theme: studio.theme
                        baseHeight: 48
                        Layout.fillWidth: true
                        Layout.preferredWidth: heroActions.columns === 2 ? heroActions.undoWidth : 1
                        readonly property string fullLabel: studio.theme.themeUndoLabel === "직전 설정" ? "직전 설정으로 되돌리기" : "‘" + studio.theme.themeUndoLabel + "’로 되돌리기"
                        text: width >= heroActions.undoWidth ? fullLabel : "되돌리기"
                        label: fullLabel
                        ToolTip.visible: hovered || visualFocus
                        ToolTip.text: label
                        enabled: !studio.composing && studio.theme.canUndoTheme === true
                        onClicked: if (studio.theme.undoThemeChange()) studio.syncColorFields(true)
                    }
                    TouchButton {
                        id: saveButton
                        objectName: "saveThemeCombination"
                        theme: studio.theme
                        baseHeight: 48
                        Layout.fillWidth: true
                        Layout.preferredWidth: heroActions.columns === 2 ? heroActions.saveWidth : 1
                        text: "꾸밈 저장"
                        Accessible.checkable: true
                        Accessible.checked: studio.saveOpen
                        onClicked: {
                            studio.saveOpen = !studio.saveOpen;
                            if (studio.saveOpen && !studio.pendingLookName) studio.saveLookSource = "current";
                            if (studio.saveOpen && studio.canSaveLook)
                                lookName.forceActiveFocus(Qt.OtherFocusReason);
                        }
                    }
                }
                Caption {
                    objectName: "themeUndoTarget"
                    visible: undoButton.enabled && undoButton.text !== undoButton.fullLabel
                    text: undoButton.fullLabel
                }
                RevealPanel {
                    objectName: "themeSaveReveal"
                    theme: studio.theme
                    expanded: studio.saveOpen
                    Segmented {
                        objectName: "saveLookSource"
                        theme: studio.theme
                        Layout.fillWidth: true
                        visible: studio.composing || studio.saveLookSource === "draft"
                        enabled: !studio.pendingLookName
                        label: "저장할 꾸밈"
                        options: [["current", "현재 적용"], ["draft", "조합판"]]
                        current: studio.saveLookSource
                        onChosen: value => studio.saveLookSource = value
                    }
                    Caption {
                        visible: studio.saveLookSource === "draft" && !studio.canSaveLookSource
                        text: "저장할 변경이 없거나 충돌이 있습니다. 조합판을 확인해 주세요."
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        StudioField {
                            id: lookName
                            objectName: "inlineProfileName"
                            placeholderText: studio.canSaveLook ? "저장할 이름" : "저장 8개 가득 참"
                            Accessible.name: "저장할 꾸밈 이름"
                            maximumLength: 32
                            enabled: studio.canSaveLook && !studio.pendingLookName && !studio.theme.savingSettings
                            inputMethodHints: Qt.ImhNone
                            submit: studio.saveLook
                            Keys.onEscapePressed: {
                                studio.saveOpen = false;
                                saveButton.forceActiveFocus(Qt.OtherFocusReason);
                            }
                        }
                        TouchButton {
                            id: inlineSave
                            objectName: "saveInlineProfile"
                            theme: studio.theme
                            text: "저장"
                            baseHeight: 52
                            accent: enabled
                            enabled: studio.canSubmitLook && !!lookName.text.trim()
                            onClicked: studio.saveLook()
                        }
                    }
                }
            }
        }
    }

    Group {
        theme: studio.theme
        Layout.fillWidth: true
        ListRow {
            id: pairingRow
            objectName: "themeMotionPairToggle"
            theme: studio.theme
            text: "재질과 움직임 맞추기"
            note: studio.catalogueName(studio.theme.materialCatalog, studio.motionPair.material)
                + " · 추천 " + studio.dessertLabel(studio.motionPair.dessert)
            divider: studio.pairingOpen
            Accessible.description: note + (studio.pairingOpen ? ", 접기" : ", 펼치기")
            onClicked: studio.pairingOpen = !studio.pairingOpen
        }
        Loader {
            id: pairingLoader
            Layout.fillWidth: true
            Layout.leftMargin: 12
            Layout.rightMargin: 12
            Layout.bottomMargin: 12
            active: studio.pairingOpen
            visible: active
            sourceComponent: ColumnLayout {
                spacing: 10
                Segmented {
                    objectName: "themeMotionPairComparison"
                    theme: studio.theme
                    Layout.fillWidth: true
                    label: "비교할 움직임"
                    options: [["current", "현재"], ["recommended", "추천"]]
                    current: studio.pairingPreview
                    onChosen: value => studio.pairingPreview = value
                }
                Caption {
                    objectName: "themeMotionPairSpecimenLabel"
                    text: studio.dessertLabel(studio.specimenDessert)
                        + (studio.pairingSample.reducedMotion || !studio.pairingSample.motionEnabled
                            ? " · 움직임 제한 적용 중" : "")
                }
                TouchButton {
                    objectName: "themeMotionPairSpecimen"
                    theme: studio.pairingSample
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    baseHeight: 56
                    curve: studio.pairingSample.surfaceRoundness
                    text: "직접 눌러 보기"
                    Accessible.description: "선택한 움직임과 재질 견본. 설정을 바꾸지 않습니다."
                    // Deliberately no clicked action, sound, or automatic replay.
                }
                Caption {
                    objectName: "themeMotionPairStatus"
                    text: studio.composing ? "조합판에서 비교만 합니다. 조합을 적용한 뒤 움직임을 선택하세요."
                        : studio.pairPending ? "움직임 저장 중 · " + studio.dessertLabel(studio.options.motionDessert)
                        : studio.options.motionDessert === studio.motionPair.dessert ? "추천 움직임이 적용되어 있어요."
                        : "현재 " + studio.dessertLabel(studio.options.motionDessert) + " · 추천 "
                            + studio.dessertLabel(studio.motionPair.dessert)
                }
                TouchButton {
                    objectName: "themeMotionPairApply"
                    theme: studio.theme
                    Layout.fillWidth: true
                    text: "추천 움직임 적용"
                    label: studio.dessertLabel(studio.motionPair.dessert) + " 움직임 적용"
                    enabled: studio.theme.settingsWritable === true && !studio.composing && !studio.theme.savingSettings
                        && studio.options.motionDessert !== studio.motionPair.dessert
                    onClicked: studio.applyMotionPair()
                }
            }
        }
    }

    TouchButton {
        objectName: "themeReadabilityToggle"
        theme: studio.theme
        baseHeight: 48
        Layout.fillWidth: true
        text: studio.readabilityOpen ? "가독성 점검 닫기" : "가독성 점검"
        Accessible.checkable: true
        Accessible.checked: studio.readabilityOpen
        onClicked: studio.readabilityOpen = !studio.readabilityOpen
    }
    Loader {
        objectName: "themeReadabilityLoader"
        Layout.fillWidth: true
        active: studio.readabilityOpen && studio.visible
        visible: active
        sourceComponent: ThemeReadability {
            theme: studio.theme
            values: studio.recipeOptions
            staged: studio.composing
        }
    }

    Segmented {
        objectName: "themeStudioMode"
        theme: studio.theme
        Layout.fillWidth: true
        label: "테마 꾸미기 방식"
        options: [["recipes", "테마"], ["mix", "직접 조합"]]
        current: studio.mode
        onChosen: value => studio.mode = value
    }

    TouchButton {
        id: draftStart
        objectName: "themeDraftStart"
        theme: studio.theme
        baseHeight: 48
        Layout.fillWidth: true
        visible: studio.recipeDraft === null
        text: "조합판 열기"
        label: "설정을 저장하지 않고 여러 요소 미리 조합하기"
        onClicked: {
            if (studio.beginRecipeDraft() && draftBoard.item)
                draftBoard.item.discard.forceActiveFocus(Qt.OtherFocusReason);
        }
    }
    Loader {
        id: draftBoard
        active: studio.composing
        visible: active
        Layout.fillWidth: true
        sourceComponent: DraftBoard {}
    }
    component DraftBoard: Rectangle {
        objectName: "themeDraftBoard"
        readonly property alias preview: draftPreview
        readonly property alias discard: draftDiscard
        implicitHeight: draftContent.implicitHeight + 24
        radius: studio.theme.radius
        color: studio.theme.card
        border.width: 1
        border.color: studio.theme.stroke
        ColumnLayout {
            id: draftContent
            anchors.fill: parent
            anchors.margins: 12
            spacing: 10
            Heading { text: "조합판 · 적용 전" }
            Caption {
                objectName: "themeDraftStatus"
                text: studio.draftApplying !== null ? "조합 저장 중…"
                    : studio.recipeDraftPlan.conflicts.length ? "다른 설정에서 같은 요소를 변경했습니다. 현재 설정을 기준으로 다시 조합하거나 취소하세요."
                    : studio.recipeDraftPlan.count ? "변경 " + studio.recipeDraftPlan.count + "개 · 아직 저장되지 않음"
                    : "카드를 선택하여 재료를 모아 보세요."
            }
            ThemePreview {
                id: draftPreview
                objectName: "themeDraftPreview"
                Layout.fillWidth: true
                Layout.preferredHeight: 172
                theme: studio.theme
                backdropRadius: Math.max(0, studio.theme.radius - draftContent.anchors.margins)
                values: studio.draftMotionKey ? JSON.parse(studio.draftMotionKey) : studio.recipeOptions
                motionSpecimen: studio.pairingOpen && studio.visible
                specimenDessert: studio.specimenDessert
            }
            Caption { text: "적용 전까지 저장하지 않습니다." }
            TouchButton {
                id: reviewToggle
                objectName: "themeDraftReviewToggle"
                theme: studio.theme
                Layout.fillWidth: true
                text: studio.draftReviewOpen ? "변경 내역 닫기" : "변경 내역 보기 · " + studio.recipeDraftPlan.count + "개"
                visible: studio.recipeDraftPlan.count > 0 || studio.draftReviewOpen
                Accessible.checkable: true
                Accessible.checked: studio.draftReviewOpen
                onClicked: studio.draftReviewOpen = !studio.draftReviewOpen
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: studio.draftReviewOpen
                spacing: 8
                Caption {
                    visible: studio.draftReview.length === 0
                    text: "현재 설정과 다른 요소가 없습니다."
                }
                Repeater {
                    model: studio.draftReview
                    RowLayout {
                        id: reviewRow
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 8
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            spacing: 3
                            Caption {
                                text: reviewRow.modelData.label + (reviewRow.modelData.conflict ? " · 충돌" : "")
                                font.bold: true
                                color: reviewRow.modelData.conflict ? studio.theme.berry : studio.theme.ink
                            }
                            Caption {
                                text: "현재: " + reviewRow.modelData.before + "\n조합: " + reviewRow.modelData.after
                            }
                        }
                        TouchButton {
                            objectName: "themeDraftReset_" + reviewRow.modelData.id
                            theme: studio.theme
                            Layout.minimumWidth: 72
                            baseHeight: 48
                            text: "제거"
                            label: reviewRow.modelData.label + " 변경만 제거"
                            enabled: studio.draftApplying === null
                            onClicked: {
                                // The activated row can disappear immediately.
                                reviewToggle.forceActiveFocus(Qt.OtherFocusReason);
                                studio.resetDraftGroup(reviewRow.modelData.id);
                            }
                        }
                    }
                }
            }
            TouchButton {
                objectName: "themeDraftRebase"
                theme: studio.theme
                Layout.fillWidth: true
                visible: studio.recipeDraftPlan.conflicts.length > 0
                enabled: visible && studio.draftApplying === null
                text: "내 조합 유지 · 새 기준 사용"
                label: "충돌한 요소에는 조합판의 값을 유지하고 새 기준을 사용"
                onClicked: studio.resolveDraftConflicts(true)
            }
            TouchButton {
                objectName: "themeDraftKeepCurrent"
                theme: studio.theme
                Layout.fillWidth: true
                visible: studio.recipeDraftPlan.conflicts.length > 0
                enabled: visible && studio.draftApplying === null
                text: "충돌한 요소만 현재 설정 유지"
                label: "충돌한 조합 요소만 버리고 다른 편집은 보존"
                onClicked: studio.resolveDraftConflicts(false)
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    objectName: "themeDraftUndo"
                    theme: studio.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    text: "조합 되돌리기"
                    enabled: studio.draftUndoStack.length > 0 && studio.draftApplying === null
                    onClicked: studio.stepDraft(false)
                }
                TouchButton {
                    objectName: "themeDraftRedo"
                    theme: studio.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    text: "다시 실행"
                    enabled: studio.draftRedoStack.length > 0 && studio.draftApplying === null
                    onClicked: studio.stepDraft(true)
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    id: draftDiscard
                    objectName: "themeDraftDiscard"
                    theme: studio.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    text: "취소"
                    enabled: studio.draftApplying === null
                    onClicked: studio.discardRecipeDraft()
                }
                TouchButton {
                    objectName: "themeDraftApply"
                    theme: studio.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    text: "한 번에 적용"
                    strong: true
                    enabled: studio.recipeDraftPlan.count > 0 && studio.recipeDraftPlan.conflicts.length === 0
                        && studio.draftApplying === null && studio.theme.settingsWritable && !studio.theme.savingSettings
                    onClicked: studio.applyRecipeDraft()
                }
            }
        }
    }

    ColumnLayout {
        visible: studio.mode === "recipes"
        Layout.fillWidth: true
        spacing: 12
        Heading {
            text: "테마에서 가져오기"
        }
        GridLayout {
            objectName: "recipeScopeSelector"
            Layout.fillWidth: true
            columns: width >= 660 ? 6 : width >= 330 ? 3 : 2
            columnSpacing: 6
            rowSpacing: 6
            Repeater {
                model: ThemeCatalog.recipeScopes
                TouchButton {
                    id: scopeButton
                    required property var modelData
                    readonly property bool selected: studio.recipeParentScope === modelData.id
                    objectName: "recipeScope_" + modelData.id
                    theme: studio.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: 48
                    text: (selected ? "✓ " : "") + modelData.name
                    label: modelData.name + " 가져오기"
                    accent: selected
                    Accessible.role: Accessible.RadioButton
                    Accessible.checkable: true
                    Accessible.checked: selected
                    Accessible.description: modelData.note
                    onClicked: studio.recipeScope = modelData.id
                }
            }
        }
        GridLayout {
            objectName: "recipeSubscopeSelector"
            visible: studio.recipeSubscopeOptions.length > 0
            enabled: visible
            Layout.fillWidth: true
            columns: width >= 560 ? Math.max(1, studio.recipeSubscopeOptions.length) : width >= 330 ? 3 : 2
            columnSpacing: 6
            rowSpacing: 6
            Repeater {
                model: studio.recipeSubscopeOptions
                TouchButton {
                    required property var modelData
                    readonly property bool selected: studio.recipeScope === modelData.id
                    objectName: "recipeSubscope_" + modelData.id
                    theme: studio.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: 48
                    text: (selected ? "✓ " : "") + modelData.name
                    label: modelData.name + " 가져오기"
                    accent: selected
                    Accessible.role: Accessible.RadioButton
                    Accessible.checkable: true
                    Accessible.checked: selected
                    Accessible.description: modelData.note
                    onClicked: studio.recipeScope = modelData.id
                }
            }
        }
        GridLayout {
            objectName: "recipeMaterialTargets"
            visible: studio.recipeScope === "material" || studio.opticalScope
            enabled: visible
            Layout.fillWidth: true
            columns: width >= 600 ? 5 : width >= 330 ? 3 : 2
            columnSpacing: 6
            rowSpacing: 6
            Repeater {
                model: studio.recipeScope === "material" || studio.opticalScope ? ThemeCatalog.recipeMaterialTargets : []
                TouchButton {
                    required property var modelData
                    readonly property bool selected: studio.recipeTarget === modelData.id
                    objectName: "recipeMaterialTarget_" + modelData.id
                    theme: studio.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: 48
                    text: (selected ? "✓ " : "") + modelData.name
                    label: modelData.name + " " + studio.currentScope.name + " 가져오기"
                    accent: selected
                    Accessible.role: Accessible.RadioButton
                    Accessible.checkable: true
                    Accessible.checked: selected
                    onClicked: {
                        if (studio.opticalScope) studio.recipeOpticalTarget = modelData.id;
                        else studio.recipeMaterialTarget = modelData.id;
                    }
                }
            }
        }
        Caption {
            objectName: "recipeScopeDescription"
            text: (studio.recipeScope === "material" && studio.recipeTarget !== "global"
                ? "고른 부위의 재질만 바꿉니다. 다른 부위와 강도는 유지합니다."
                : studio.opticalScope && studio.recipeTarget !== "global"
                    ? "고른 부위의 " + studio.currentScope.name + "만 직접 지정합니다. 전체 강도와 다른 채널은 유지합니다."
                    : studio.currentScope.note) + " 카드에서 적용할 모습을 미리 볼 수 있습니다."
        }
        Caption {
            visible: (studio.recipeScope === "material" || studio.recipeScope === "body") && studio.recipeTarget === "global"
                && ThemeCatalog.surfaceRoles.every(role => (studio.recipeOptions.surfaceMaterials || {})[role]
                    && studio.recipeOptions.surfaceMaterials[role] !== "inherit")
            text: "모든 부위가 별도 재질을 사용 중입니다. 전체 기본 재질을 바꿔도 표면의 재질은 유지됩니다."
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ToolField {
                id: recipeSearch
                objectName: "themeRecipeSearch"
                theme: studio.theme
                label: "테마 이름, 재질, 장식 검색"
                placeholderText: "테마 검색"
                maximumLength: 120
                Keys.onPressed: event => {
                    if (event.key === Qt.Key_Escape && !inputMethodComposing && text.length) {
                        clear();
                        event.accepted = true;
                    }
                }
            }
            TouchButton {
                objectName: "themeRecipeSearchClear"
                theme: studio.theme
                Layout.preferredWidth: 48
                baseHeight: 48
                text: "×"
                label: "테마 검색어 지우기"
                visible: recipeSearch.text.length > 0
                onClicked: {
                    recipeSearch.forceActiveFocus(Qt.TabFocusReason);
                    recipeSearch.clear();
                }
            }
        }
        GridLayout {
            objectName: "recipeFilter"
            Layout.fillWidth: true
            columns: width >= 660 ? 7 : width >= 600 ? 4 : width >= 330 ? 3 : 2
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
                        radius: studio.controlRadius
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
            visible: studio.recipeQuery.trim() !== "" && studio.filteredRecipes.length > 0
            text: "검색 결과 " + studio.filteredRecipes.length + "개"
        }
        Caption {
            objectName: "themeGalleryEmpty"
            visible: studio.filteredRecipes.length === 0
            text: studio.recipeQuery.trim() !== "" ? "검색한 테마가 없습니다. 검색어 또는 분류를 바꿔 보세요."
                : studio.recipeFilter === "favorites" ? "카드의 ♡로 즐겨찾기" : "이 분류에 테마가 없습니다."
        }
        GridLayout {
            id: gallery
            Layout.fillWidth: true
            // Preserve readable title and favourite hit target instead of
            // compressing four specimens into a medium-width panel.
            columns: width >= 880 ? 4 : width >= 640 ? 3 : width >= 400 ? 2 : 1
            columnSpacing: 12
            rowSpacing: 12
            // Share one position binding across cards. Include the intermediate
            // layouts so opening a disclosure also moves the visible interval.
            readonly property Flickable viewport: {
                for (let item = parent; item; item = item.parent)
                    if (item instanceof Flickable) return item;
                return null;
            }
            readonly property real viewportTop: {
                if (!viewport) return 0;
                let top = viewport.contentY;
                for (let item = gallery; item && item !== viewport.contentItem; item = item.parent)
                    top -= item.y;
                return top;
            }
            Repeater {
                model: studio.displayedRecipes
                ThemeRecipeCard {
                    required property var modelData
                    theme: studio.theme
                    recipe: modelData
                    // Keep the real buttons and footer in the focus chain.
                    // The fixed-height preview needs no layout placeholder.
                    renderSpecimen: visible && (!gallery.viewport ||
                        (gallery.y > 0 && y + height > gallery.viewportTop - 48
                         && y < gallery.viewportTop + gallery.viewport.height + 48))
                    scope: studio.recipeScope
                    targetRole: studio.recipeTarget
                    previewBase: studio.recipePreviewBase
                    staged: studio.recipeDraft !== null
                    applicationEnabled: studio.draftApplying === null
                    chosen: scope === "all" ? studio.matchedRecipe === modelData.id
                        : ThemeCatalog.scopeMatches(studio.recipeOptions, modelData.id, scope, targetRole)
                    favorite: (studio.options.favoriteThemes || []).indexOf(modelData.id) >= 0
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    onClicked: studio.pickRecipe(modelData.id, scope, targetRole)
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
            text: "더 보기 (" + (studio.filteredRecipes.length - studio.displayedRecipes.length) + ")"
            onClicked: studio.galleryLimit += 8
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            TouchButton {
                objectName: "shuffleTheme"
                theme: studio.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                text: "무작위 조합"
                label: "색과 재질, 장식, 효과를 무작위로 조합하기"
                enabled: studio.draftApplying === null
                onClicked: studio.shuffleRecipe(false)
            }
            TouchButton {
                objectName: "shuffleThemeKeepColors"
                theme: studio.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                text: "색은 두고 섞기"
                label: "현재 색을 유지하고 재질, 장식, 효과를 무작위로 조합하기"
                enabled: studio.draftApplying === null
                onClicked: studio.shuffleRecipe(true)
            }
        }
    }

    Loader {
        id: mixer
        active: studio.mixVisited
        visible: studio.mode === "mix"
        enabled: studio.draftApplying === null
        Layout.fillWidth: true
        sourceComponent: Mixer {}
        onLoaded: studio.syncColorFields(true)
    }
    component Mixer: GridLayout {
        readonly property alias accentInput: accentField
        readonly property alias tintInput: tintField
        readonly property alias pressInput: pressField
        columns: width >= 620 ? 2 : 1
        columnSpacing: 24
        rowSpacing: 24

        Section {
            Heading { text: "색" }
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
                        readonly property bool chosen: studio.detailOptions.flavour === modelData
                        objectName: "colour" + modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: 90
                        focusPolicy: Qt.StrongFocus
                        Accessible.name: sample.name
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: chosen
                        onClicked: studio.editOption("flavour", modelData)
                        background: Rectangle {
                            radius: Math.min(width / 2, height / 2, studio.theme.radius)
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
            TabBar {
                id: colorModes
                objectName: "themeColorMode"
                readonly property real trackRadius: Math.min(height / 2, studio.theme.radius)
                Layout.fillWidth: true
                Accessible.name: "테마 색 바꾸기"
                // [value, shown label, spoken name]
                readonly property var options: [["palette", "테마 색", "테마 색 그대로"], ["accent", "강조색", "강조색만 바꾸기"],
                    ["custom", "강조·바탕", "강조색과 바탕색"]]
                currentIndex: options.findIndex(option => option[0] === studio.colorMode)
                padding: 4
                spacing: 2
                function selectTab(index) {
                    const next = (index + count) % count;
                    studio.chooseColorMode(options[next][0]);
                    itemAt(next).forceActiveFocus(Qt.TabFocusReason);
                }
                background: Rectangle { radius: colorModes.trackRadius; color: studio.theme.card }
                Repeater {
                    model: colorModes.options
                    TabButton {
                        id: tab
                        required property var modelData
                        text: modelData[1]
                        focusPolicy: checked || activeFocus ? Qt.StrongFocus : Qt.ClickFocus
                        Accessible.name: modelData[2]
                        padding: 4
                        implicitHeight: Math.max(48, contentItem.implicitHeight + 8)
                        height: colorModes.availableHeight
                        onClicked: studio.chooseColorMode(modelData[0])
                        Keys.onLeftPressed: colorModes.selectTab(colorModes.currentIndex + (mirrored ? 1 : -1))
                        Keys.onRightPressed: colorModes.selectTab(colorModes.currentIndex + (mirrored ? -1 : 1))
                        background: Rectangle {
                            radius: Math.max(0, colorModes.trackRadius - colorModes.padding)
                            color: tab.checked ? studio.theme.tint : tab.hovered ? studio.theme.hover : "transparent"
                            border.width: tab.visualFocus ? 2 : 0
                            border.color: studio.theme.berry
                        }
                        contentItem: Text {
                            text: tab.text
                            wrapMode: Text.Wrap
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            color: tab.checked ? studio.theme.berry : studio.theme.ink
                            font.family: studio.theme.fontFamily
                            font.pixelSize: studio.theme.typeScale.control
                        }
                    }
                }
            }
            Caption { text: "강조색" }
            ColorSwatches {}
            Caption { visible: studio.colorMode === "custom"; text: "바탕색" }
            ColorSwatches { tint: true; visible: studio.colorMode === "custom" }
            Caption { text: "눌림 색" }
            RowLayout {
                Layout.fillWidth: true
                Segmented {
                    objectName: "pressColorMode"
                    Layout.fillWidth: true
                    theme: studio.theme
                    label: "눌림 색"
                    options: [["auto", "자동"], ["custom", "직접 선택"]]
                    current: studio.detailOptions.pressColorMode || "auto"
                    onChosen: value => studio.editOption("pressColorMode", value)
                }
                TouchButton {
                    objectName: "pressColorSample"
                    theme: studio.editingPreview.sampleTheme
                    text: "눌러 보기"
                    label: "눌림 색 눌러 보기"
                    strong: true
                }
            }
            ColorSwatches { press: true; visible: studio.detailOptions.pressColorMode === "custom" }
            Flow {
                id: colorActions
                objectName: "themeColorActions"
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    objectName: "themeHexToggle"
                    theme: studio.theme
                    width: Math.min(implicitWidth, colorActions.width)
                    baseHeight: 48
                    text: studio.hexOpen ? "입력 닫기" : "직접 입력"
                    label: studio.hexOpen ? "직접 입력 닫기" : "직접 입력"
                    Accessible.checkable: true
                    Accessible.checked: studio.hexOpen
                    onClicked: studio.hexOpen = !studio.hexOpen
                }
                PalettePicker {
                    id: photoPicker
                    theme: studio.theme
                    draftApply: studio.composing ? studio.editAppearance : null
                    // Results get a full line; the idle action stays beside the other tools.
                    width: message || suggestions.length ? colorActions.width
                        : Math.min(implicitWidth, colorActions.width)
                }
                TouchButton {
                    objectName: "themeColorPreviewToggle"
                    theme: studio.theme
                    width: Math.min(implicitWidth, colorActions.width)
                    baseHeight: 48
                    text: studio.colorComparisonOpen ? "비교 닫기" : "밝게·어둡게 비교"
                    label: studio.colorComparisonOpen ? "밝게·어둡게 비교 닫기" : "밝게·어둡게 비교"
                    Accessible.checkable: true
                    Accessible.checked: studio.colorComparisonOpen
                    onClicked: studio.colorComparisonOpen = !studio.colorComparisonOpen
                }
            }
            RevealPanel {
                objectName: "themeHexReveal"
                theme: studio.theme
                expanded: studio.hexOpen
                spacing: 8
                RowLayout {
                    Layout.fillWidth: true
                    visible: studio.detailOptions.pressColorMode === "custom"
                    StudioField {
                        id: pressField
                        objectName: "customPressColorField"
                        placeholderText: "#3978BA"
                        Accessible.name: "눌림 색 6자리 HEX"
                        text: studio.detailOptions.customPressColor || ""
                        submit: () => {
                            const hex = AppearanceColors.normalizeHex(text);
                            if (hex) studio.editOption("customPressColor", hex);
                        }
                    }
                    TouchButton {
                        theme: studio.theme
                        text: "눌림 색 적용"
                        enabled: !!AppearanceColors.normalizeHex(pressField.text)
                        onClicked: pressField.submit()
                    }
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 10
                    rowSpacing: 6
                    Caption { text: "강조색" }
                    Caption { text: "바탕색" }
                    // Keep invalid long input intact so it can be corrected.
                    StudioField {
                        id: accentField
                        objectName: "customAccentField"
                        placeholderText: "#A34F70"
                        Accessible.name: "사용자 강조색 6자리 HEX"
                        Accessible.description: "# 뒤에 여섯 자리 16진수를 입력하세요. 앞뒤 공백은 제거합니다."
                    }
                    StudioField {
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
                        Layout.preferredWidth: 28
                        Layout.preferredHeight: 28
                        radius: Math.min(height / 2, studio.controlRadius)
                        color: studio.draftAccent || studio.theme.card
                        border.width: 1
                        border.color: studio.theme.stroke
                    }
                    Rectangle {
                        Layout.preferredWidth: 28
                        Layout.preferredHeight: 28
                        radius: Math.min(height / 2, studio.controlRadius)
                        color: studio.colorMode === "accent" ? studio.editingPreview.sampleTheme.tint : studio.draftTint || studio.theme.card
                        border.width: 1
                        border.color: studio.theme.stroke
                    }
                    TouchButton {
                        objectName: "applyCustomColors"
                        theme: studio.theme
                        Layout.fillWidth: true
                        text: studio.colorMode === "accent" ? "강조색 적용" : "두 색 적용"
                        enabled: studio.validColorDraft
                        onClicked: studio.applyColors()
                    }
                }
                Caption {
                    objectName: "themeColorValidation"
                    visible: !studio.validColorDraft
                    text: "6자리 색상 코드 · 예: #F5CEDB"
                    color: studio.theme.berry
                    Accessible.role: Accessible.AlertMessage
                }
            }
            RevealPanel {
                id: comparison
                objectName: "themeColorComparisonReveal"
                theme: studio.theme
                expanded: studio.colorComparisonOpen
                Loader {
                    Layout.fillWidth: true
                    active: comparison.transition.retained
                    sourceComponent: GridLayout {
                        objectName: "themeColorComparisonGrid"
                        columns: studio.theme.darkPalettes && width >= Math.max(360,
                            lightSample.minimumReadWidth + darkSample.minimumReadWidth + columnSpacing) ? 2 : 1
                        columnSpacing: 10
                        rowSpacing: 10
                        AccentPreview {
                            id: lightSample
                            objectName: "themeLightColorPreview"
                            Layout.minimumWidth: 0
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 1
                            theme: studio.theme
                            samplePalette: studio.theme.lightPalettes[studio.detailOptions.flavour]
                            themeOptions: studio.draftColorOptions
                            title: "밝은 화면"
                            dark: false
                            seed: studio.draftAccent || studio.detailOptions.customAccent
                            custom: studio.draftColorOptions.colorMode !== "palette"
                            cornerRadius: studio.detailOptions.surfaceRoundness
                        }
                        AccentPreview {
                            id: darkSample
                            objectName: "themeDarkColorPreview"
                            Layout.minimumWidth: 0
                            visible: studio.theme.darkPalettes !== null
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 1
                            theme: studio.theme
                            samplePalette: (studio.theme.darkPalettes || studio.theme.lightPalettes)[studio.detailOptions.flavour]
                            themeOptions: studio.draftColorOptions
                            title: "어두운 화면"
                            dark: !!studio.theme.darkPalettes
                            seed: studio.draftAccent || studio.detailOptions.customAccent
                            custom: studio.draftColorOptions.colorMode !== "palette"
                            cornerRadius: studio.detailOptions.surfaceRoundness
                        }
                    }
                }
            }
        }

        Section {
            Heading { text: "재질" }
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
                        readonly property bool chosen: studio.detailOptions.material === modelData.id
                        objectName: "material_" + modelData.id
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
                        onClicked: studio.editOption("material", modelData.id)
                        background: Rectangle {
                            radius: Math.min(width / 2, height / 2, studio.theme.radius)
                            color: materialButton.down ? studio.theme.pressed : studio.theme.card
                            border.width: materialButton.chosen || materialButton.visualFocus ? 2 : 1
                            border.color: materialButton.chosen || materialButton.visualFocus ? studio.theme.berry : studio.theme.stroke
                        }
                        contentItem: ColumnLayout {
                            spacing: 8
                            Rectangle {
                                id: materialStage
                                readonly property var sample: studio.editingPreview.sampleTheme
                                Layout.fillWidth: true
                                Layout.preferredHeight: 48
                                radius: Math.max(0, Math.min(height / 2, materialButton.background.radius - materialButton.padding))
                                gradient: Gradient {
                                    orientation: Gradient.Horizontal
                                    GradientStop { position: 0; color: Qt.tint(materialStage.sample.paper, Qt.rgba(materialStage.sample.tint.r, materialStage.sample.tint.g, materialStage.sample.tint.b, 0.72)) }
                                    GradientStop { position: 0.48; color: Qt.tint(materialStage.sample.paper, Qt.rgba(materialStage.sample.tint.r, materialStage.sample.tint.g, materialStage.sample.tint.b, 0.72)) }
                                    GradientStop { position: 0.52; color: Qt.tint(materialStage.sample.paper, Qt.rgba(materialStage.sample.berry.r, materialStage.sample.berry.g, materialStage.sample.berry.b, 0.24)) }
                                    GradientStop { position: 1; color: Qt.tint(materialStage.sample.paper, Qt.rgba(materialStage.sample.berry.r, materialStage.sample.berry.g, materialStage.sample.berry.b, 0.24)) }
                                }
                                Accessible.ignored: true
                                MaterialSurface {
                                    objectName: "materialSample_" + materialButton.modelData.id
                                    anchors.fill: parent
                                    anchors.margins: 4
                                    theme: materialStage.sample
                                    materialOverride: materialButton.modelData.id
                                    decorationOverride: "none"
                                    effectLayersOverride: []
                                    color: studio.editingPreview.colorForMaterial(materialButton.modelData.id)
                                    radius: Math.max(0, materialStage.radius - anchors.margins)
                                    // A corner reflection and content, rather than a floating dash.
                                    Rectangle {
                                        x: 8
                                        y: 6
                                        width: 14
                                        height: 1.5
                                        radius: 0.75
                                        color: Qt.rgba(1, 1, 1, 0.65)
                                    }
                                    Rectangle {
                                        x: 7
                                        y: 6
                                        width: 1.5
                                        height: 7
                                        radius: 0.75
                                        color: Qt.rgba(1, 1, 1, 0.45)
                                    }
                                    Row {
                                        x: 10
                                        anchors.bottom: parent.bottom
                                        anchors.bottomMargin: 9
                                        spacing: 5
                                        Rectangle { width: 6; height: 6; radius: 3; color: materialStage.sample.berry }
                                        Rectangle { y: 1; width: 16; height: 4; radius: 1; color: materialStage.sample.ink }
                                    }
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
            Group {
                theme: studio.theme
                visible: studio.hasTranslucentSurface
                AdjustRow {
                    theme: studio.theme
                    title: "불투명도"
                    keyName: "opacityPercent"
                    value: studio.detailOptions.opacityPercent
                    minimum: 82
                    maximum: 96
                    increment: 2
                    unit: "%"
                    divider: false
                    onSettled: amount => studio.editOption("opacityPercent", amount)
                }
            }
            Caption {
                objectName: "themeBlurStatus"
                visible: studio.hasTranslucentSurface
                text: studio.blurAvailable ? qsTr("배경 흐림 활성 · 아크릴·유리 지원") : qsTr("배경 흐림 미지원 · 불투명 표시")
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
        }

        Section {
            Heading { text: "장식" }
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
                        readonly property bool chosen: studio.detailOptions.decoration === modelData.id
                        objectName: "decoration_" + modelData.id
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
                        onClicked: studio.editOption("decoration", modelData.id)
                        background: Rectangle {
                            radius: Math.min(width / 2, height / 2, studio.theme.radius)
                            color: decorationButton.down ? studio.theme.pressed : studio.theme.card
                            border.width: decorationButton.chosen || decorationButton.visualFocus ? 2 : 1
                            border.color: decorationButton.chosen || decorationButton.visualFocus ? studio.theme.berry : studio.theme.stroke
                        }
                        contentItem: ColumnLayout {
                            spacing: 6
                            Item {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 64
                                clip: true
                                // Ornaments are only painted on surfaces at least 100x72.
                                MaterialSurface {
                                    objectName: "decorationSample"
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    anchors.bottom: parent.bottom
                                    width: Math.max(100, parent.width)
                                    height: 72
                                    theme: studio.editingPreview.sampleTheme
                                    materialOverride: "milk"
                                    decorationOverride: decorationButton.modelData.id
                                    decorationStrengthOverride: 100
                                    effectLayersOverride: []
                                    color: studio.editingPreview.colorForMaterial("milk")
                                    radius: Math.max(0, decorationButton.background.radius - decorationButton.padding)
                                }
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
            Group {
                theme: studio.theme
                AdjustRow {
                    theme: studio.theme
                    title: "장식 농도"
                    keyName: "decorationStrength"
                    value: studio.detailOptions.decorationStrength
                    minimum: 0
                    maximum: 100
                    increment: 5
                    unit: "%"
                    enabled: studio.detailOptions.decoration !== "none"
                    divider: false
                    onSettled: amount => studio.editOption("decorationStrength", amount)
                }
            }
        }

        ThemeEffectsSettings {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            theme: studio.theme
            previewTheme: studio.editingPreview.sampleTheme
            options: studio.detailOptions
            editOption: studio.editOption
        }

        Section {
            Heading { text: "질감" }
            Group {
                theme: studio.theme
                AdjustRow {
                    theme: studio.theme
                    title: "둥글기"
                    keyName: "surfaceRoundness"
                    value: studio.detailOptions.surfaceRoundness
                    minimum: 8
                    maximum: 40
                    increment: 2
                    onSettled: amount => studio.editOption("surfaceRoundness", amount)
                }
                AdjustRow {
                    theme: studio.theme
                    title: "광택"
                    keyName: "glossStrength"
                    value: studio.detailOptions.glossStrength
                    minimum: 0
                    maximum: 100
                    increment: 5
                    unit: "%"
                    onSettled: amount => studio.editOption("glossStrength", amount)
                }
                AdjustRow {
                    theme: studio.theme
                    title: "결"
                    keyName: "textureStrength"
                    value: studio.detailOptions.textureStrength
                    minimum: 0
                    maximum: 100
                    increment: 5
                    unit: "%"
                    onSettled: amount => studio.editOption("textureStrength", amount)
                }
                AdjustRow {
                    theme: studio.theme
                    title: "그림자"
                    keyName: "shadowStrength"
                    value: studio.detailOptions.shadowStrength
                    minimum: 0
                    maximum: 100
                    increment: 5
                    unit: "%"
                    divider: false
                    onSettled: amount => studio.editOption("shadowStrength", amount)
                }
            }
        }
        ThemeRoleSettings {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            theme: studio.theme
            options: studio.detailOptions
            editOption: studio.editOption
            editRole: studio.editRole
        }
    }
}
