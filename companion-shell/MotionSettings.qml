pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "motion.js" as Recipes

// The studio owns its scrolling so it remains usable inside a short tablet sheet.
Item {
    id: studio
    required property var theme
    implicitHeight: 860
    readonly property bool wideLayout: width >= 760 && height >= 480
    property bool compactPreviewOpen: false
    property real adjustmentPosition: 0
    property var requestedRecipe: null
    // Fine tuning is a second level; rhythm and texture cover the common choice.
    property bool tuningOpen: false
    // Retain the sliders once opened, including pending settings writes.
    property bool tuningVisited: false
    onTuningOpenChanged: if (tuningOpen) tuningVisited = true
    property bool changedOnly: false
    property bool exchangeOpen: false
    readonly property var changedControls: Recipes.changedControls(options)
    function isModified(key) { return Recipes.value(options, key) !== Recipes.defaultValue(key); }
    // Show each requested value while its write is in flight.
    readonly property var options: theme.editingOptions
    // A saved recipe is removed only on a second tap within a few seconds.
    property int pendingRemoval: -1
    function corner(limit) { return Math.max(4, Math.min(theme.radius, limit)); }
    function requestRemoval(index) {
        if (pendingRemoval === index) {
            pendingRemoval = -1;
            removalTimeout.stop();
            return theme.removeMotionRecipe(index);
        }
        pendingRemoval = index;
        removalTimeout.restart();
        return false;
    }
    Timer { id: removalTimeout; interval: 4000; onTriggered: studio.pendingRemoval = -1 }
    readonly property int existingRecipeIndex: options.motionRecipes.findIndex(recipe => recipe.name === recipeName.text.trim())
    readonly property bool spatial: theme.animationsEnabled && !theme.reducedMotion
    readonly property var currentBase: Recipes.bases.find(item => item.id === options.motionBase) || Recipes.bases[0]
    readonly property var currentDessert: Recipes.desserts.find(item => item.id === options.motionDessert) || Recipes.desserts[0]
    readonly property var groups: {
        const result = [];
        for (const control of Recipes.controls) if (!result.includes(control.group)) result.push(control.group);
        return result;
    }
    function recipeLabel(recipe) {
        const base = Recipes.bases.find(item => item.id === recipe.motionBase);
        const dessert = Recipes.desserts.find(item => item.id === recipe.motionDessert);
        return (base ? base.label : "마시멜로") + " · " + (dessert ? dessert.label : "마시멜로");
    }
    function positionControl(key) {
        return ["motionStrength", "motionDistance", "elasticity", "damping", "stretch", "pressDepth", "follow", "stagger", "gestureMass", "gestureStiffness", "gestureDampingRatio", "gestureNonlinearDamping", "curveX1", "curveY1", "curveX2", "curveY2", "keyframeTime1", "keyframeValue1", "keyframeTime2", "keyframeValue2", "gestureHorizontalSpring", "gestureVerticalSpring", "gestureScaleSpring", "gestureRotationSpring", "pinchRebound", "sheetBackPreview", "sheetSharedElement", "pressRipple", "gestureElevation", "gestureParallax", "liquidBridge", "motionBlur", "surfaceMotionBlur", "glassRefraction", "surfaceGlass", "gestureVelocityDeformation", "notificationExpandReveal", "widgetReflow", "transitionMomentum", "islandMorphMomentum", "islandContentBlend", "gestureDeformation", "gestureMomentum", "gestureSpring", "springFrequency", "gestureResistance", "gestureBoundarySoftness", "gestureCollision", "gestureSettleFactor", "gestureVelocitySmoothing", "pinchZoom", "pinchTwist", "pinchPan", "gestureDistanceTiming", "gestureVelocityTiming", "gestureExitFactor"].includes(key) || /Gesture(Spring|Resistance)$/.test(key) || /^timeline(?:EntryRotation|(?:X|Y|Scale|Rotation|Opacity)?(?:Count|Time[1-6]|Value[1-6]))$/.test(key);
    }
    function inputControl(key) {
        return key === "gestureDistanceSensitivity" || key === "gestureFlickSensitivity" || key === "gestureHoldDuration"
            || /^gestureTouch(?:pad)?(?:Distance|Flick)Factor$/.test(key)
            || /^sheet(?:Pair|Three|Corner)Sensitivity$/.test(key);
    }
    function formatValue(value, unit) {
        return Number(Number(value).toFixed(2)) + (unit || "");
    }
    function showPreview() {
        if (!wideLayout) {
            adjustmentPosition = scroll.contentY;
            compactPreviewOpen = true;
            previewScroll.contentY = 0;
        }
        Qt.callLater(() => {
            if (previewLoader.item && (studio.wideLayout || studio.compactPreviewOpen))
                previewLoader.item.replay();
        });
    }
    function returnToAdjustments() {
        compactPreviewOpen = false;
        Qt.callLater(() => {
            scroll.contentY = Math.max(0, Math.min(adjustmentPosition, scroll.contentHeight - scroll.height));
        });
    }
    function recipeMatches(recipe) {
        const current = Recipes.recipe(theme, "");
        const saved = Recipes.recipe(recipe, "");
        return JSON.stringify(current) === JSON.stringify(saved);
    }
    function loadRecipe(index) {
        const saved = options.motionRecipes[index];
        if (!saved) return;
        requestedRecipe = {name: saved.name, previousText: recipeName.text};
        if (!theme.applyMotionRecipe(index)) requestedRecipe = null;
        else Qt.callLater(finishRecipeLoad);
    }
    function finishRecipeLoad() {
        if (!requestedRecipe || theme.savingSettings) return;
        // A later write can be queued behind the load. Wait for the whole
        // request to finish, and never replace a name the user has since typed.
        if (!theme.settingsMessage && recipeName.text === requestedRecipe.previousText)
            recipeName.text = requestedRecipe.name;
        requestedRecipe = null;
    }
    onWideLayoutChanged: if (wideLayout) compactPreviewOpen = false
    function revealKeyboardFocus() {
        const focused = studio.Window.window ? studio.Window.window.activeFocusItem : null;
        if (!focused || ![Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason].includes(focused.focusReason)) return;
        let ancestor = focused.parent;
        while (ancestor && ancestor !== body) ancestor = ancestor.parent;
        if (!ancestor) return;
        const point = focused.mapToItem(body, 0, 0);
        const limit = Math.max(0, scroll.contentHeight - scroll.height);
        if (point.y < scroll.contentY)
            scroll.contentY = Math.max(0, point.y - 8);
        else if (point.y + focused.height > scroll.contentY + scroll.height)
            scroll.contentY = Math.min(limit, point.y + focused.height - scroll.height + 8);
    }
    Connections {
        target: studio.Window.window
        function onActiveFocusItemChanged() { Qt.callLater(studio.revealKeyboardFocus); }
    }
    Connections {
        target: studio.theme
        function onSettingsCommitted() { Qt.callLater(studio.finishRecipeLoad); }
        function onSettingsSaveFailed() { Qt.callLater(studio.finishRecipeLoad); }
        function onSavingSettingsChanged() { if (!studio.theme.savingSettings) Qt.callLater(studio.finishRecipeLoad); }
    }

    component Caption: Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: studio.theme.secondary
        font.family: studio.theme.fontFamily
        font.pixelSize: studio.theme.typeScale.caption + 1
    }
    component Heading: Text {
        Layout.fillWidth: true
        color: studio.theme.ink
        font.family: studio.theme.fontFamily
        font.pixelSize: 20
        font.weight: Font.Bold
        Accessible.role: Accessible.Heading
    }
    component RecipeHeading: ColumnLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            Layout.fillWidth: true
            text: studio.currentBase.label + " × " + studio.currentDessert.label
            wrapMode: Text.Wrap
            color: studio.theme.berry
            font.family: studio.theme.fontFamily
            font.pixelSize: 24
            font.weight: Font.Bold
            Accessible.role: Accessible.Heading
        }
        Caption { objectName: "motionCustomizedNote"; visible: studio.theme.motionCustomized; text: "세부 조절 적용 중" }
    }
    // Caveats stay folded; assistive technology still gets them from the button.
    component Details: ColumnLayout {
        id: details
        required property string name
        required property string body
        property string about: ""
        property bool open: false
        Layout.fillWidth: true
        spacing: 4
        TouchButton {
            objectName: details.name + "Toggle"
            theme: studio.theme
            plain: true
            text: details.open ? "자세히 닫기" : "자세히"
            label: details.about + " " + text
            Accessible.description: details.body
            Accessible.checkable: true
            Accessible.checked: details.open
            onClicked: details.open = !details.open
        }
        Caption {
            objectName: details.name
            visible: details.open
            text: details.body
        }
    }
    component HistoryButton: TouchButton {
        id: history
        property bool forward: false
        readonly property PressSurface face: background as PressSurface
        theme: studio.theme
        Layout.preferredWidth: studio.wideLayout ? 136 : 48
        implicitWidth: studio.wideLayout ? 136 : 48
        label: forward ? "움직임 변경 다시 적용" : "움직임 변경 되돌리기"
        Accessible.description: "보관함과 접근성 설정은 유지합니다."
        contentItem: Item {
            transform: Translate { x: history.face ? history.face.contentOffsetX : 0; y: history.face ? history.face.contentOffset : 0 }
            RowLayout {
                anchors.centerIn: parent
                spacing: 8
                ShellGlyph {
                    id: historyGlyph
                    theme: studio.theme
                    source: Qt.resolvedUrl("icons/restore.svg")
                    Layout.preferredWidth: 20
                    Layout.preferredHeight: 20
                    transform: Scale { origin.x: historyGlyph.width / 2; xScale: history.forward ? -1 : 1 }
                }
                Text {
                    visible: studio.wideLayout
                    text: history.forward ? "다시 적용" : "되돌리기"
                    color: studio.theme.ink
                    font.family: studio.theme.fontFamily
                    font.pixelSize: studio.theme.typeScale.control
                    font.weight: Font.DemiBold
                }
            }
        }
    }
    component ChoiceCard: Button {
        id: card
        required property var choice
        property bool selected: false
        property bool dessert: false
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        implicitHeight: Math.max(56, cardText.implicitHeight + 24)
        padding: 12
        focusPolicy: Qt.StrongFocus
        Accessible.role: Accessible.RadioButton
        Accessible.name: choice.label
        Accessible.description: choice.description
        Accessible.checkable: true
        Accessible.checked: selected
        background: Rectangle {
            radius: studio.corner(20)
            color: card.down || card.visualFocus ? studio.theme.pressed : card.selected ? studio.theme.tint : studio.theme.card
            border.width: card.selected || card.visualFocus ? 2 : 0
            border.color: studio.theme.berry
        }
        contentItem: ColumnLayout {
            id: cardText
            spacing: 7
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Rectangle {
                    visible: card.dessert
                    Layout.preferredWidth: 24
                    Layout.preferredHeight: 24
                    radius: card.choice.id === "macaron" || card.choice.id === "mochi" ? 12 : card.choice.id === "jelly" ? 6 : 9
                    color: card.selected ? studio.theme.paper : studio.theme.tint
                    Rectangle {
                        visible: !card.selected
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: card.choice.id === "macaron" ? 10 : 4
                        width: parent.width - 6
                        height: card.choice.id === "caramel" ? 8 : 3
                        radius: 2
                        color: studio.theme.berry
                        opacity: card.choice.id === "marshmallow" || card.choice.id === "mochi" ? 0.18 : 0.5
                    }
                    Text {
                        anchors.centerIn: parent
                        visible: card.selected
                        text: "✓"
                        color: studio.theme.berry
                        font.family: studio.theme.fontFamily
                        font.pixelSize: 14
                        Accessible.ignored: true
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: card.choice.label
                    wrapMode: Text.Wrap
                    color: studio.theme.ink
                    font.family: studio.theme.fontFamily
                    font.pixelSize: studio.theme.typeScale.control
                    font.weight: Font.DemiBold
                }
                Text {
                    visible: card.selected && !card.dessert
                    text: "✓"
                    color: studio.theme.berry
                    font.family: studio.theme.fontFamily
                    font.pixelSize: 16
                    Accessible.ignored: true
                }
            }
        }
    }
    component MotionSlider: ColumnLayout {
        id: row
        required property var definition
        readonly property real selectedValue: studio.theme.motionValue(definition.key)
        readonly property bool modified: studio.isModified(definition.key)
        visible: !studio.changedOnly || modified
        property bool ready: false
        property bool awaitingSave: false
        Layout.fillWidth: true
        spacing: 0
        opacity: enabled ? 1 : 0.48
        enabled: studio.inputControl(definition.key) ? studio.theme.touchGesturesEnabled !== false
            : studio.theme.animationsEnabled && (!studio.positionControl(definition.key) || studio.spatial)
        onSelectedValueChanged: if (ready && !slider.pressed && !awaitingSave) slider.value = selectedValue
        Component.onCompleted: { slider.value = selectedValue; ready = true; }
        function reconcile() {
            if (!ready || slider.pressed || studio.theme.savingSettings) return;
            awaitingSave = false;
            slider.value = selectedValue;
        }
        function commit() {
            if (!ready) return;
            const requested = slider.value;
            // A second adjustment can intentionally return to the old accepted
            // value while the first write is still pending. Queue that too.
            if (awaitingSave || Math.abs(requested - selectedValue) > 0.0001) {
                awaitingSave = true;
                if (!studio.theme.setMotionOption(definition.key, requested)) awaitingSave = false;
            }
            Qt.callLater(reconcile);
        }
        Connections {
            target: studio.theme
            function onSettingsCommitted() { Qt.callLater(row.reconcile); }
            function onSettingsSaveFailed() { Qt.callLater(row.reconcile); }
            function onSavingSettingsChanged() { if (!studio.theme.savingSettings) Qt.callLater(row.reconcile); }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 16
            Layout.rightMargin: 16
            Layout.topMargin: 14
            spacing: 8
            Text {
                Layout.fillWidth: true
                text: row.definition.label
                wrapMode: Text.Wrap
                color: studio.theme.ink
                font.family: studio.theme.fontFamily
                font.pixelSize: studio.theme.typeScale.control
            }
            Text {
                text: studio.formatValue(slider.value, row.definition.unit)
                color: studio.theme.berry
                font.family: studio.theme.fontFamily
                font.pixelSize: studio.theme.typeScale.control
                font.weight: Font.DemiBold
            }
            TouchButton {
                objectName: "motionReset-" + row.definition.key
                theme: studio.theme
                visible: row.modified
                Layout.preferredWidth: 48
                Layout.preferredHeight: 48
                plain: true
                symbol: "edit-undo"
                label: row.definition.label + " 기본값 " + studio.formatValue(row.definition.defaultValue, row.definition.unit)
                onClicked: {
                    slider.value = row.definition.defaultValue;
                    row.awaitingSave = true;
                    if (!studio.theme.resetMotionOption(row.definition.key)) row.awaitingSave = false;
                    Qt.callLater(row.reconcile);
                }
            }
        }
        Slider {
            id: slider
            objectName: "motion-" + row.definition.key
            Layout.fillWidth: true
            Layout.leftMargin: 16
            Layout.rightMargin: 16
            implicitHeight: 48
            from: row.definition.min
            to: row.definition.max
            stepSize: row.definition.step
            snapMode: Slider.SnapAlways
            focusPolicy: Qt.StrongFocus
            Accessible.name: row.definition.label
            // The value comes first so a screen reader says what is set, then what it does.
            Accessible.description: studio.formatValue(value, row.definition.unit) + ", "
                + studio.formatValue(from, row.definition.unit) + "부터 "
                + studio.formatValue(to, row.definition.unit) + "까지"
                + (row.definition.description ? ". " + row.definition.description : "")
            onPressedChanged: if (!pressed) row.commit()
            onMoved: if (!pressed) row.commit()
            // Shift+arrow and Page Up/Down take about a tenth of the range;
            // Home and End go to the ends. Plain arrows stay with the slider.
            readonly property real largeStep: stepSize * Math.max(2, Math.round((to - from) / stepSize / 10))
            Keys.onPressed: event => {
                const shift = (event.modifiers & Qt.ShiftModifier) !== 0;
                if ((event.modifiers & ~(Qt.ShiftModifier | Qt.KeypadModifier)) !== Qt.NoModifier) return;
                const forward = mirrored ? Qt.Key_Left : Qt.Key_Right;
                const back = mirrored ? Qt.Key_Right : Qt.Key_Left;
                let target = NaN;
                if (event.key === Qt.Key_Home && !shift) target = from;
                else if (event.key === Qt.Key_End && !shift) target = to;
                else if (event.key === Qt.Key_PageUp || shift && (event.key === forward || event.key === Qt.Key_Up)) target = value + largeStep;
                else if (event.key === Qt.Key_PageDown || shift && (event.key === back || event.key === Qt.Key_Down)) target = value - largeStep;
                if (isNaN(target)) return;
                event.accepted = true;
                if (pressed) return;
                target = Math.max(from, Math.min(to, from + Math.round((target - from) / stepSize) * stepSize));
                if (Math.abs(target - value) <= 0.0001) return;
                value = target;
                row.commit();
            }
            background: Item {
                Rectangle {
                    // Keyboard focus ring; the thumb alone changes too little to see.
                    anchors.fill: parent
                    anchors.leftMargin: -6
                    anchors.rightMargin: -6
                    radius: 12
                    color: "transparent"
                    border.width: slider.visualFocus ? 2 : 0
                    border.color: studio.theme.berry
                }
                Rectangle {
                    x: slider.leftPadding
                    y: (slider.height - height) / 2
                    width: slider.availableWidth
                    height: 6
                    radius: 3
                    color: studio.theme.tint
                    Rectangle { width: slider.visualPosition * parent.width; height: parent.height; radius: 3; color: studio.theme.berry }
                }
            }
            handle: Rectangle {
                x: slider.leftPadding + slider.visualPosition * (slider.availableWidth - width)
                y: (slider.height - height) / 2
                width: 26
                height: 26
                radius: 13
                color: studio.theme.berry
                border.width: slider.pressed || slider.visualFocus ? 3 : 5
                border.color: studio.theme.paper
            }
        }
        Item { Layout.preferredHeight: 8 }
        Rectangle { Layout.fillWidth: true; Layout.leftMargin: 16; Layout.rightMargin: 16; height: 1; color: studio.theme.tint }
    }
    component ControlGroup: ColumnLayout {
        id: controlGroup
        required property string groupName
        visible: (groupName !== "사용자 곡선" || Recipes.value(studio.options, "curve") === "custom")
            && (groupName !== "키프레임" || Recipes.value(studio.options, "curve") === "keyframes")
            && (groupName !== "다중 키프레임" || Recipes.value(studio.options, "curve") === "timeline")
            && (!["가로 이동 트랙","세로 이동 트랙","크기 트랙","회전 트랙","불투명도 트랙"].includes(groupName)
                || (curveEditor.timelineMode && curveEditor.independent && groupName === curveEditor.trackGroup))
            && (!studio.changedOnly || studio.changedControls.some(control => control.group === groupName))
        Layout.fillWidth: true
        spacing: 8
        Caption { text: controlGroup.groupName; Accessible.role: Accessible.Heading }
        Group {
            theme: studio.theme
            Repeater {
                model: Recipes.controls.filter(control => {
                    if (control.group !== controlGroup.groupName) return false;
                    const match = /^timeline(X|Y|Scale|Rotation|Opacity)?(Time|Value)([1-6])$/.exec(control.key);
                    const countKey=/^timeline(X|Y|Scale|Rotation|Opacity)Count$/.exec(control.key);
                    if(countKey) return curveEditor.detached && controlGroup.groupName===curveEditor.trackGroup;
                    if(!match) return true;
                    if(!match[1]) return Number(match[3])<=Recipes.value(studio.options,"timelineCount");
                    const axis=match[1].toLowerCase(),detached=Recipes.timelineDetached(studio.options,axis);
                    if(match[2]==="Time" && !detached) return false;
                    return Number(match[3])<=Recipes.timelineTrackHandles(studio.options,axis).length/2;
                })
                MotionSlider { required property var modelData; definition: modelData }
            }
        }
    }

    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: historyBar.top
        anchors.bottomMargin: 10
        spacing: 20
        Flickable {
            id: previewScroll
            objectName: "motionPreviewScroll"
            visible: studio.wideLayout || studio.compactPreviewOpen
            Layout.fillHeight: true
            Layout.fillWidth: !studio.wideLayout
            Layout.preferredWidth: studio.wideLayout ? Math.min(320, studio.width * 0.36) : -1
            contentWidth: width
            contentHeight: previewColumn.implicitHeight + 12
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            ScrollIndicator.vertical: ScrollIndicator {}
            ColumnLayout {
                id: previewColumn
                width: previewScroll.width
                spacing: 16
                RecipeHeading {}
                Loader {
                    id: previewLoader
                    objectName: "motionPreviewLoader"
                    // On compact screens the adjustment page is initially
                    // shown. Keep an opened preview alive to retain its mode
                    // and comparison state when returning to adjustments.
                    property bool retained: false
                    active: studio.wideLayout || studio.compactPreviewOpen || retained
                    onLoaded: retained = true
                    Layout.fillWidth: true
                    sourceComponent: MotionPreview {
                        objectName: "motionPreview"
                        theme: studio.theme
                        compact: previewScroll.height < 540
                    }
                }
            }
        }
        Flickable {
            id: scroll
            objectName: "motionSettingsScroll"
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: studio.wideLayout || !studio.compactPreviewOpen
            contentWidth: width
            contentHeight: body.implicitHeight + 12
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            ScrollIndicator.vertical: ScrollIndicator {}
            ColumnLayout {
                id: body
                width: scroll.width
                spacing: 24
                RecipeHeading { visible: !studio.wideLayout }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Heading { text: "리듬" }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: width >= 760 ? 5 : width >= 470 ? 3 : 2
                        columnSpacing: 8
                        rowSpacing: 8
                        Repeater {
                            model: Recipes.bases
                            ChoiceCard {
                                required property var modelData
                                choice: modelData
                                objectName: "motionBase-" + choice.id
                                selected: studio.options.motionBase === choice.id
                                onClicked: studio.theme.applyStyle(choice.id)
                            }
                        }
                    }
                }
                ColumnLayout {
                    objectName: "motionDessertSection"
                    Layout.fillWidth: true
                    spacing: 10
                    Heading { text: "질감" }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: width >= 440 ? 4 : 2
                        columnSpacing: 8
                        rowSpacing: 8
                        Repeater {
                            model: Recipes.desserts
                            ChoiceCard {
                                required property var modelData
                                choice: modelData
                                objectName: "motionDessert-" + choice.id
                                selected: studio.options.motionDessert === choice.id
                                dessert: true
                                onClicked: studio.theme.applyDessert(choice.id)
                            }
                        }
                    }
                }
                ColumnLayout {
                    objectName: "motionTuningSection"
                    Layout.fillWidth: true
                    spacing: 12
                    TouchButton {
                        objectName: "motionTuningToggle"
                        theme: studio.theme
                        Layout.fillWidth: true
                        text: studio.tuningOpen ? "세부 조절 닫기" : "세부 조절"
                        Accessible.checkable: true
                        Accessible.checked: studio.tuningOpen
                        onClicked: studio.tuningOpen = !studio.tuningOpen
                    }
                    Caption {
                        visible: studio.tuningOpen && !studio.spatial
                        text: !studio.theme.animationsEnabled ? "애니메이션 꺼짐 · 값은 유지"
                            : "움직임 줄이기 중 · 이동 값 잠김"
                    }
                    TouchButton {
                        objectName: "motionChangedOnly"
                        theme: studio.theme
                        Layout.fillWidth: true
                        visible: studio.tuningOpen
                        text: studio.changedOnly ? "전체 보기" : "변경한 값만 (" + studio.changedControls.length + ")"
                        Accessible.checkable: true
                        Accessible.checked: studio.changedOnly
                        onClicked: studio.changedOnly = !studio.changedOnly
                    }
                    Caption {
                        visible: studio.tuningOpen && studio.changedOnly && studio.changedControls.length === 0
                        text: "변경한 숫자 값이 없습니다"
                    }
                    Repeater {
                        model: studio.tuningOpen ? Recipes.choices.filter(choice => !/^timeline(?:X|Y|Scale|Rotation|Opacity)(?:Mode|Timing)$/.test(choice.key)) : []
                        ColumnLayout {
                            id: choiceRow
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 8
                            Caption { text: choiceRow.modelData.label; Accessible.role: Accessible.Heading }
                            GridLayout {
                                Layout.fillWidth: true
                                columns: width >= 520 ? choiceRow.modelData.options.length : 2
                                columnSpacing: 6
                                rowSpacing: 6
                                Repeater {
                                    model: choiceRow.modelData.options
                                    TouchButton {
                                        required property var modelData
                                        theme: studio.theme
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 1
                                        objectName: "motionChoice-" + choiceRow.modelData.key + "-" + modelData.id
                                        text: modelData.label
                                        accent: studio.theme.motionValue(choiceRow.modelData.key) === modelData.id
                                        Accessible.role: Accessible.RadioButton
                                        Accessible.checkable: true
                                        Accessible.checked: accent
                                        onClicked: studio.theme.setMotionOption(choiceRow.modelData.key, modelData.id)
                                    }
                                }
                            }
                        }
                    }
                    Segmented {
                        objectName: "motionTimelineTrackSelector"
                        visible: studio.tuningOpen && curveEditor.timelineMode
                        theme: studio.theme
                        Layout.fillWidth: true
                        label: "애니메이션 트랙"
                        options: [["master","공통"],["x","X"],["y","Y"],["scale","크기"]]
                        current: curveEditor.trackAxis
                        onChosen: axis => curveEditor.trackAxis = axis
                    }
                    Segmented {
                        objectName: "motionTimelineExtraTrackSelector"
                        visible: studio.tuningOpen && curveEditor.timelineMode
                        theme: studio.theme
                        Layout.fillWidth: true
                        label: "추가 애니메이션 트랙"
                        options: [["rotation","견본 회전"],["opacity","불투명도"]]
                        current: curveEditor.trackAxis
                        onChosen: axis => curveEditor.trackAxis = axis
                    }
                    RowLayout {
                        visible: curveEditor.timelineMode && curveEditor.trackAxis !== "master" && studio.tuningOpen
                        Layout.fillWidth: true
                        TouchButton {
                            objectName: "motionTimelineTrackLink"
                            theme: studio.theme
                            Layout.fillWidth: true
                            text: curveEditor.independent ? (curveEditor.trackAxis==="opacity" ? "기본 페이드 연결" : "공통 곡선 연결") : "독립 곡선 만들기"
                            enabled: curveEditor.enabled && !curveEditor.draft
                            onClicked: {
                                if (curveEditor.independent) studio.theme.linkMotionTimeline(curveEditor.trackAxis);
                                else studio.theme.setMotionTimeline(curveEditor.points,curveEditor.trackAxis);
                            }
                        }
                    }
                    TouchButton {
                        objectName: "motionTimelineTimeLink"
                        theme: studio.theme
                        visible: studio.tuningOpen && curveEditor.timelineMode && curveEditor.independent
                        Layout.fillWidth: true
                        text: curveEditor.detached ? "공통 시간축으로 다시 연결" : "독립 시간축 만들기"
                        enabled: curveEditor.enabled && !curveEditor.draft
                        onClicked: studio.theme.setMotionTimelineTiming(curveEditor.trackAxis,!curveEditor.detached)
                    }
                    Item {
                        id: curveEditor
                        objectName: "motionCustomCurveEditor"
                        readonly property string curveMode: Recipes.value(studio.options, "curve")
                        readonly property bool timelineMode: curveMode === "timeline"
                        readonly property bool keyframeMode: curveMode === "keyframes" || timelineMode
                        visible: studio.tuningOpen && (curveMode === "custom" || keyframeMode)
                        onCurveModeChanged: { cancelEdit(); selectedHandle = -1; }
                        enabled: studio.spatial
                        Layout.fillWidth: true
                        Layout.preferredHeight: 184
                        property var draft: null
                        property int grabbed: -1
                        property int selectedHandle: -1
                        property string trackAxis: "master"
                        onTrackAxisChanged: { cancelEdit(); selectedHandle = -1; }
                        readonly property bool independent: trackAxis !== "master"
                            && Recipes.value(studio.options,"timeline"+Recipes.timelineAxisKey(trackAxis)+"Mode")==="independent"
                        readonly property bool detached: Recipes.timelineDetached(studio.options,trackAxis)
                        readonly property bool ownsTimes: trackAxis==="master" || detached
                        onDetachedChanged: { cancelEdit(); selectedHandle=-1; }
                        readonly property string trackGroup: trackAxis === "x" ? "가로 이동 트랙"
                            : trackAxis === "y" ? "세로 이동 트랙" : trackAxis === "rotation" ? "회전 트랙"
                            : trackAxis === "opacity" ? "불투명도 트랙" : "크기 트랙"
                        readonly property var points: draft || (timelineMode ? Recipes.timelineTrackHandles(studio.options,trackAxis)
                            : keyframeMode ? Recipes.keyframeHandles(studio.options) : Recipes.customBezier(studio.options))
                        readonly property int handleCount: keyframeMode ? points.length / 2 : 2
                        readonly property var spline: timelineMode ? Recipes.timelineCurve(points)
                            : keyframeMode ? Recipes.keyframeCurve(points) : points
                        readonly property int precisionIndex: selectedHandle>=0 && selectedHandle<points.length ? selectedHandle : 0
                        function selectKey(step) {
                            if(!timelineMode || draft || !enabled) return;
                            selectedHandle=Math.max(0,Math.min(points.length-2,precisionIndex+step*2));
                        }
                        function nudgeKey(dt,dv) {
                            if(!timelineMode || draft || !enabled) return;
                            const next=Recipes.nudgeTimelineKey(points,precisionIndex,trackAxis,ownsTimes,dt,dv);
                            if(!next || next.every((v,i)=>v===points[i])) return;
                            selectedHandle=precisionIndex;
                            studio.theme.setMotionTimeline(next,trackAxis);
                        }
                        function addKey() {
                            if (!timelineMode || !ownsTimes || handleCount >= 6 || draft) return;
                            const added = Recipes.addTimelineKey(points);
                            if (added.index < 0) return;
                            selectedHandle = added.index;
                            studio.theme.setMotionTimeline(added.points,trackAxis,"insert",added.index/2);
                        }
                        function removeKey() {
                            if (!timelineMode || !ownsTimes || handleCount <= 1 || draft) return;
                            const next = points.slice();
                            const index = precisionIndex;
                            next.splice(index,2);
                            selectedHandle = Math.min(index,next.length-2);
                            studio.theme.setMotionTimeline(next,trackAxis,"remove",index/2);
                        }
                        readonly property real plotLeft: 20
                        readonly property real plotRight: Math.max(plotLeft + 1, width - 20)
                        readonly property real plotTop: 12
                        readonly property real plotBottom: Math.max(plotTop + 1, height - 12)
                        readonly property color curveColor: studio.theme.berry
                        readonly property color gridColor: studio.theme.secondary
                        function plotX(value) { return plotLeft + value * (plotRight - plotLeft); }
                        function plotY(value) { return plotTop + (1.3 - value) / 1.6 * (plotBottom - plotTop); }
                        function editPoint(px, py) {
                            if (grabbed < 0 || !draft) return;
                            const next = draft.slice();
                            const rawX = Math.round(100 * (px - plotLeft) / (plotRight - plotLeft)) / 100;
                            const rawY = Math.round(100 * (1.3 - 1.6 * (py - plotTop) / (plotBottom - plotTop))) / 100;
                            next[grabbed] = timelineMode && !ownsTimes ? next[grabbed]
                                : timelineMode ? Recipes.bounded(rawX, next[grabbed], grabbed > 0 ? next[grabbed-2]+0.04 : 0.04,
                                    grabbed+2 < next.length ? next[grabbed+2]-0.04 : 0.96)
                                : keyframeMode
                                  ? Recipes.bounded(rawX, 0.25, grabbed === 0 ? 0.1 : 0.55, grabbed === 0 ? 0.45 : 0.9)
                                  : Recipes.bounded(rawX, 0, grabbed === 0 ? 0 : next[0], grabbed === 0 ? next[2] : 1);
                            next[grabbed + 1] = timelineMode && trackAxis==="opacity"
                                ? Recipes.bounded(rawY,0,grabbed>0?next[grabbed-1]:0,
                                    grabbed+2<next.length?next[grabbed+3]:1)
                                : Recipes.bounded(rawY, 0, -0.3, 1.3);
                            draft = next;
                        }
                        function cancelEdit() { grabbed = -1; draft = null; }
                        function repaintIfVisible() { if (visible && curveCanvas) curveCanvas.requestPaint(); }
                        onSplineChanged: repaintIfVisible()
                        onPointsChanged: {
                            if (selectedHandle >= handleCount*2) selectedHandle = -1;
                            repaintIfVisible();
                        }
                        onSelectedHandleChanged: repaintIfVisible()
                        onCurveColorChanged: repaintIfVisible()
                        onGridColorChanged: repaintIfVisible()
                        onVisibleChanged: { if (!visible) cancelEdit(); else if (curveCanvas) curveCanvas.requestPaint(); }
                        onEnabledChanged: if (!enabled) cancelEdit()
                        Canvas {
                            id: curveCanvas
                            anchors.fill: parent
                            onWidthChanged: requestPaint()
                            onHeightChanged: requestPaint()
                            onPaint: {
                                const ctx = getContext("2d");
                                ctx.clearRect(0, 0, width, height);
                                const editor = curveEditor, p = editor.points;
                                ctx.strokeStyle = editor.gridColor;
                                ctx.globalAlpha = 0.25;
                                ctx.lineWidth = 1;
                                for (const level of [0, 0.5, 1]) {
                                    ctx.beginPath(); ctx.moveTo(editor.plotX(0), editor.plotY(level));
                                    ctx.lineTo(editor.plotX(1), editor.plotY(level)); ctx.stroke();
                                }
                                ctx.beginPath();
                                if (!editor.keyframeMode) {
                                    ctx.moveTo(editor.plotX(0), editor.plotY(0)); ctx.lineTo(editor.plotX(p[0]), editor.plotY(p[1]));
                                    ctx.moveTo(editor.plotX(1), editor.plotY(1)); ctx.lineTo(editor.plotX(p[2]), editor.plotY(p[3]));
                                } else {
                                    for (let i = 0; i < editor.handleCount*2; i += 2) {
                                        ctx.moveTo(editor.plotX(p[i]), editor.plotY(0));
                                        ctx.lineTo(editor.plotX(p[i]), editor.plotY(p[i + 1]));
                                    }
                                }
                                ctx.stroke();
                                ctx.globalAlpha = 1;
                                ctx.strokeStyle = editor.curveColor;
                                ctx.lineWidth = 2;
                                ctx.beginPath();
                                ctx.moveTo(editor.plotX(0), editor.plotY(0));
                                const curve = editor.spline;
                                for (let i = 0; i < curve.length; i += 6)
                                    ctx.bezierCurveTo(editor.plotX(curve[i]), editor.plotY(curve[i + 1]),
                                        editor.plotX(curve[i + 2]), editor.plotY(curve[i + 3]), editor.plotX(curve[i + 4]), editor.plotY(curve[i + 5]));
                                ctx.stroke();
                                ctx.fillStyle = editor.curveColor;
                                for (let i = 0; i < editor.handleCount*2; i += 2) {
                                    ctx.beginPath(); ctx.arc(editor.plotX(p[i]), editor.plotY(p[i + 1]),
                                        editor.timelineMode && editor.precisionIndex === i ? 10 : 7, 0, Math.PI * 2); ctx.fill();
                                }
                            }
                        }
                        MouseArea {
                            objectName: "motionCurveEditorInput"
                            anchors.fill: parent
                            enabled: curveEditor.enabled
                            preventStealing: true
                            onPressed: mouse => {
                                const p = curveEditor.points;
                                let best = -1, distance = 26;
                                for (let i = 0; i < curveEditor.handleCount*2; i += 2) {
                                    const d = Math.hypot(mouse.x-curveEditor.plotX(p[i]), mouse.y-curveEditor.plotY(p[i+1]));
                                    if (d <= distance) { best = i; distance = d; }
                                }
                                if (best < 0) { mouse.accepted = false; return; }
                                curveEditor.grabbed = best;
                                curveEditor.selectedHandle = best;
                                curveEditor.draft = p.slice();
                            }
                            onPositionChanged: mouse => curveEditor.editPoint(mouse.x, mouse.y)
                            onReleased: mouse => {
                                if (curveEditor.grabbed < 0 || !curveEditor.draft) return;
                                curveEditor.editPoint(mouse.x, mouse.y);
                                if (curveEditor.timelineMode) studio.theme.setMotionTimeline(curveEditor.draft,curveEditor.trackAxis);
                                else if (curveEditor.keyframeMode) studio.theme.setMotionKeyframes(curveEditor.draft.slice(0, 4));
                                else studio.theme.setCustomBezier(curveEditor.draft.slice(0, 4));
                                curveEditor.cancelEdit();
                            }
                            onCanceled: curveEditor.cancelEdit()
                        }
                    }
                    RowLayout {
                        visible: curveEditor.visible && curveEditor.timelineMode && curveEditor.ownsTimes
                        Layout.fillWidth: true
                        TouchButton {
                            objectName: "motionTimelineAdd"
                            theme: studio.theme
                            Layout.fillWidth: true
                            text: "키 추가"
                            enabled: curveEditor.enabled && !curveEditor.draft && curveEditor.handleCount < 6
                            onClicked: curveEditor.addKey()
                        }
                        TouchButton {
                            objectName: "motionTimelineRemove"
                            theme: studio.theme
                            Layout.fillWidth: true
                            text: "키 삭제"
                            enabled: curveEditor.enabled && !curveEditor.draft && curveEditor.handleCount > 1
                            onClicked: curveEditor.removeKey()
                        }
                    }
                    ColumnLayout {
                        objectName: "motionTimelinePrecision"
                        visible: curveEditor.visible && curveEditor.timelineMode
                        Layout.fillWidth: true
                        spacing: 6
                        Caption {
                            text: "선택 키 · " + (curveEditor.precisionIndex/2+1) + "/" + curveEditor.handleCount
                            Accessible.role: Accessible.Heading
                        }
                        Text {
                            objectName: "motionTimelinePrecisionValue"
                            Layout.fillWidth: true
                            text: "시간 " + (100*curveEditor.points[curveEditor.precisionIndex]).toFixed(1)
                                + "% · 값 " + curveEditor.points[curveEditor.precisionIndex+1].toFixed(3)
                                + (curveEditor.ownsTimes?"":" · 공통 시간 고정")
                            color: studio.theme.secondary
                            font.family: studio.theme.fontFamily
                            font.pixelSize: studio.theme.typeScale.caption
                            wrapMode: Text.Wrap
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            columns: 2
                            columnSpacing: 6
                            rowSpacing: 6
                            Repeater {
                                model: [["previous","이전 키"],["next","다음 키"],["timeMinus","시간 −1%"],["timePlus","시간 +1%"],
                                    ["valueMinus","값 −0.01"],["valuePlus","값 +0.01"]]
                                TouchButton {
                                    required property var modelData
                                    objectName: "motionPrecision-"+modelData[0]
                                    theme: studio.theme
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    text: modelData[1]
                                    enabled: curveEditor.enabled && !curveEditor.draft
                                        && (modelData[0]==="previous"?curveEditor.precisionIndex>0
                                            :modelData[0]==="next"?curveEditor.precisionIndex<curveEditor.points.length-2
                                            :modelData[0].startsWith("time")?curveEditor.ownsTimes:true)
                                    onClicked: {
                                        switch(modelData[0]){
                                        case "previous": curveEditor.selectKey(-1); break;
                                        case "next": curveEditor.selectKey(1); break;
                                        case "timeMinus": curveEditor.nudgeKey(-0.01,0); break;
                                        case "timePlus": curveEditor.nudgeKey(0.01,0); break;
                                        case "valueMinus": curveEditor.nudgeKey(0,-0.01); break;
                                        case "valuePlus": curveEditor.nudgeKey(0,0.01); break;
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Caption {
                        visible: curveEditor.visible
                        text: !curveEditor.timelineMode ? "점을 끌어 조절"
                            : curveEditor.ownsTimes ? "키 " + curveEditor.handleCount + "/6"
                            : curveEditor.trackAxis === "rotation" ? "견본 전용 회전"
                            : curveEditor.trackAxis === "opacity" ? "진입 페이드" : "세로로 끌어 독립 곡선"
                    }
                    Details {
                        visible: curveEditor.visible
                        name: "motionCurveDetails"
                        about: "곡선 편집"
                        body: curveEditor.timelineMode
                            ? (curveEditor.ownsTimes
                                ? "내부 키 " + curveEditor.handleCount + "/6 · 키 추가는 가장 넓은 간격, 삭제는 표시된 선택 키. 시간 간격 0.04 이상."
                                : curveEditor.trackAxis==="rotation" ? "견본 전용 회전입니다. 시작 회전각을 지정하고 키 값을 편집하세요."
                                : curveEditor.trackAxis==="opacity" ? "실제 앱 바·패널 진입 페이드입니다. 값은 0–1, 단조 증가로 제한합니다."
                                : "공통 시간축에 연결된 위치 트랙입니다. 세로로 끌어 독립 곡선을 편집하세요. 앱 바·패널 진입에 적용됩니다.")
                            : curveEditor.keyframeMode
                            ? "두 내부 키프레임을 끌어 위치와 시각을 지정하세요. 시작·끝 고정, 구간 사이 속도 연속."
                            : "두 점을 끌거나 아래 숫자 슬라이더를 조절하세요. 진입·복귀·정착에 적용하고 퇴장·페이드·제스처 물리 모델은 유지합니다."
                    }
                    RowLayout {
                        id: controlGroups
                        objectName: "motionControlGroups"
                        visible: studio.tuningOpen
                        readonly property bool twoColumns: width >= 720
                        Layout.fillWidth: true
                        spacing: 16
                        Repeater {
                            // Keep the columns independent so groups never share empty rows.
                            model: !(studio.tuningVisited || studio.tuningOpen) ? []
                                : controlGroups.twoColumns
                                    ? [studio.groups.slice(0, 3), studio.groups.slice(3)] : [studio.groups]
                            ColumnLayout {
                                id: controlColumn
                                required property var modelData
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.alignment: Qt.AlignTop
                                spacing: 16
                                Repeater {
                                    model: controlColumn.modelData
                                    ControlGroup { required property string modelData; groupName: modelData }
                                }
                            }
                        }
                    }
                    Group {
                        theme: studio.theme
                        visible: studio.tuningOpen
                        ListRow {
                            objectName: "studioFadesToggle"
                            theme: studio.theme
                            text: "페이드"
                            Accessible.description: "나타나고 사라질 때 투명도를 바꿉니다."
                            toggle: true
                            enabled: studio.theme.animationsEnabled
                            current: studio.options.fades
                            onClicked: studio.theme.toggleOption("fades")
                        }
                        ListRow {
                            objectName: "studioAmbientToggle"
                            theme: studio.theme
                            text: "작은 생동감"
                            Accessible.description: "마스코트와 진행 중인 일의 은은한 움직임입니다."
                            toggle: true
                            enabled: studio.spatial
                            current: Recipes.value(studio.options, "ambientEnabled") === true
                            divider: false
                            onClicked: studio.theme.setMotionOption("ambientEnabled", !current)
                        }
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        visible: studio.tuningOpen
                        columns: width >= 400 && !studio.wideLayout ? 2 : 1
                        rowSpacing: 8
                        columnSpacing: 8
                        TouchButton {
                            objectName: "motionResetOverrides"
                            theme: studio.theme
                            Layout.fillWidth: true
                            text: "세부 값 되돌리기"
                            enabled: studio.theme.motionCustomized
                            onClicked: studio.theme.resetMotionOverrides()
                        }
                        TouchButton {
                            objectName: "motionBackToPreview"
                            theme: studio.theme
                            Layout.fillWidth: true
                            visible: !studio.wideLayout
                            text: "미리보기"
                            onClicked: studio.showPreview()
                        }
                    }
                }
                ColumnLayout {
                    objectName: "motionRecipeSection"
                    Layout.fillWidth: true
                    spacing: 12
                    Heading { text: "내 조합" }
                    TextField {
                        id: recipeName
                        objectName: "motionRecipeName"
                        Layout.fillWidth: true
                        implicitHeight: 52
                        maximumLength: 40
                        placeholderText: studio.options.motionRecipes.length >= 4 ? "가득 참 · 같은 이름은 덮어쓰기" : "조합 이름"
                        Accessible.name: "저장할 움직임 레시피 이름"
                        font.family: studio.theme.fontFamily
                        font.pixelSize: studio.theme.typeScale.control
                        color: studio.theme.ink
                        placeholderTextColor: studio.theme.secondary
                        selectionColor: studio.theme.berry
                        selectedTextColor: studio.theme.paper
                        leftPadding: 14
                        rightPadding: 14
                        selectByMouse: true
                        background: Rectangle { radius: studio.corner(16); color: studio.theme.card; border.width: recipeName.activeFocus ? 2 : 1; border.color: recipeName.activeFocus ? studio.theme.berry : studio.theme.tint }
                    }
                    TouchButton {
                        objectName: "motionSaveRecipe"
                        theme: studio.theme
                        Layout.fillWidth: true
                        text: studio.existingRecipeIndex >= 0
                            ? "‘" + recipeName.text.trim() + "’ 변경 저장"
                            : "지금 움직임 저장"
                        enabled: recipeName.text.trim().length > 0 && !studio.theme.savingSettings
                        accent: true
                        onClicked: studio.theme.saveMotionRecipe(recipeName.text)
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: width >= 640 ? 2 : 1
                        columnSpacing: 12
                        rowSpacing: 12
                        Repeater {
                            model: studio.options.motionRecipes
                            Rectangle {
                                id: saved
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                implicitHeight: savedContent.implicitHeight + 32
                                radius: studio.corner(20)
                                color: studio.theme.card
                                border.width: studio.recipeMatches(modelData) ? 2 : 0
                                border.color: studio.theme.berry
                                ColumnLayout {
                                    id: savedContent
                                    anchors.fill: parent
                                    anchors.margins: 16
                                    spacing: 10
                                    Text {
                                        Layout.fillWidth: true
                                        text: saved.modelData.name
                                        textFormat: Text.PlainText
                                        wrapMode: Text.Wrap
                                        color: studio.theme.ink
                                        font.family: studio.theme.fontFamily
                                        font.pixelSize: studio.theme.typeScale.body
                                        font.weight: Font.DemiBold
                                    }
                                    Caption { text: studio.recipeLabel(saved.modelData) }
                                    Caption { visible: studio.recipeMatches(saved.modelData); text: "사용 중"; color: studio.theme.berry }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        TouchButton {
                                            objectName: "motionApplyRecipe-" + saved.index
                                            theme: studio.theme
                                            Layout.fillWidth: true
                                            text: "불러오기"
                                            enabled: !studio.theme.savingSettings
                                            onClicked: studio.loadRecipe(saved.index)
                                        }
                                        TouchButton {
                                            objectName: "motionRemoveRecipe-" + saved.index
                                            theme: studio.theme
                                            Layout.fillWidth: true
                                            text: studio.pendingRemoval === saved.index ? "삭제 확인" : "지우기"
                                            plain: studio.pendingRemoval !== saved.index
                                            strong: studio.pendingRemoval === saved.index
                                            enabled: !studio.theme.savingSettings
                                            onClicked: studio.requestRemoval(saved.index)
                                        }
                                    }
                                }
                            }
                        }
                    }
                    TouchButton {
                        objectName: "motionExchangeToggle"
                        theme: studio.theme
                        Layout.fillWidth: true
                        text: studio.exchangeOpen ? "공유 닫기" : "조합 공유"
                        Accessible.checkable: true
                        Accessible.checked: studio.exchangeOpen
                        onClicked: studio.exchangeOpen = !studio.exchangeOpen
                    }
                    ColumnLayout {
                        visible: studio.exchangeOpen
                        Layout.fillWidth: true
                        spacing: 8
                        Details {
                            name: "motionExchangeDetails"
                            about: "조합 공유"
                            body: "움직임 값만 공유합니다. 가져온 조합은 저장만 하며, 불러오기를 눌러야 적용됩니다."
                        }
                        TouchButton {
                            objectName: "motionExportRecipe"
                            theme: studio.theme
                            Layout.fillWidth: true
                            text: "내보내기"
                            label: "현재 레시피 내보내기"
                            enabled: !studio.theme.savingSettings
                            onClicked: recipeExchange.text = studio.theme.exportMotionRecipe(recipeName.text)
                        }
                        TextArea {
                            id: recipeExchange
                            objectName: "motionRecipeExchange"
                            Layout.fillWidth: true
                            Layout.preferredHeight: 180
                            clip: true
                            selectByMouse: true
                            wrapMode: TextEdit.WrapAnywhere
                            placeholderText: "공유 코드 붙여 넣기"
                            Accessible.name: "움직임 레시피 JSON"
                            font.family: studio.theme.fontFamily
                            font.pixelSize: studio.theme.typeScale.caption
                            color: studio.theme.ink
                            selectionColor: studio.theme.berry
                            selectedTextColor: studio.theme.paper
                            background: Rectangle { radius: studio.corner(12); color: studio.theme.card; border.width: 1; border.color: studio.theme.tint }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            TouchButton {
                                objectName: "motionCopyRecipe"
                                theme: studio.theme
                                Layout.fillWidth: true
                                text: "복사"
                                enabled: recipeExchange.length > 0
                                onClicked: { recipeExchange.selectAll(); recipeExchange.copy(); }
                            }
                            TouchButton {
                                objectName: "motionImportRecipe"
                                theme: studio.theme
                                Layout.fillWidth: true
                                text: "조합으로 저장"
                                enabled: recipeExchange.length > 0 && recipeExchange.length <= 16384 && !studio.theme.savingSettings
                                onClicked: studio.theme.importMotionRecipe(recipeExchange.text)
                            }
                        }
                    }
                    TouchButton {
                        objectName: "motionResetAll"
                        theme: studio.theme
                        Layout.fillWidth: true
                        text: "기본 움직임으로"
                        label: "기본 움직임으로 되돌리기. 저장한 조합과 움직임 줄이기는 유지됩니다."
                        plain: true
                        onClicked: studio.theme.resetMotion()
                    }
                }
            }
        }
    }
    RowLayout {
        id: historyBar
        objectName: "motionHistoryBar"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        spacing: 8
        HistoryButton {
            objectName: "motionUndo"
            enabled: studio.theme.canUndoMotion === true
            onClicked: studio.theme.undoMotion()
        }
        HistoryButton {
            objectName: "motionRedo"
            forward: true
            enabled: studio.theme.canRedoMotion === true
            onClicked: studio.theme.redoMotion()
        }
        Item { visible: studio.wideLayout; Layout.fillWidth: true }
        TouchButton {
            objectName: "motionPreviewSwitch"
            theme: studio.theme
            visible: !studio.wideLayout
            Layout.fillWidth: true
            text: studio.compactPreviewOpen ? "조절로 돌아가기" : "미리보기"
            onClicked: studio.compactPreviewOpen ? studio.returnToAdjustments() : studio.showPreview()
        }
    }
}
