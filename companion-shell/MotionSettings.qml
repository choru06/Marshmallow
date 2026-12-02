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
    readonly property bool spatial: theme.animationsEnabled && !theme.reducedMotion
    readonly property var currentBase: Recipes.bases.find(item => item.id === theme.motionBase) || Recipes.bases[0]
    readonly property var currentDessert: Recipes.desserts.find(item => item.id === theme.motionDessert) || Recipes.desserts[0]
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
        return ["motionStrength", "motionDistance", "elasticity", "damping", "stretch", "pressDepth", "follow", "stagger"].includes(key);
    }
    function formatValue(value, unit) {
        return Number(Number(value).toFixed(2)) + (unit || "");
    }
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
    component ChoiceCard: Button {
        id: card
        required property var choice
        property bool selected: false
        property bool dessert: false
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        implicitHeight: Math.max(dessert ? 112 : 100, cardText.implicitHeight + 24)
        padding: 12
        focusPolicy: Qt.StrongFocus
        Accessible.role: Accessible.RadioButton
        Accessible.name: choice.label
        Accessible.description: choice.description
        Accessible.checkable: true
        Accessible.checked: selected
        background: Rectangle {
            radius: 20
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
                    font.pixelSize: 16
                    Accessible.ignored: true
                }
            }
            Text {
                Layout.fillWidth: true
                text: card.choice.description
                wrapMode: Text.Wrap
                color: studio.theme.secondary
                font.family: studio.theme.fontFamily
                font.pixelSize: studio.theme.typeScale.caption
            }
        }
    }
    component MotionSlider: ColumnLayout {
        id: row
        required property var definition
        readonly property real selectedValue: studio.theme.motionValue(definition.key)
        property bool ready: false
        Layout.fillWidth: true
        spacing: 0
        opacity: enabled ? 1 : 0.48
        enabled: studio.theme.animationsEnabled && (!studio.positionControl(definition.key) || studio.spatial)
        onSelectedValueChanged: if (ready && !slider.pressed) slider.value = selectedValue
        Component.onCompleted: { slider.value = selectedValue; ready = true; }
        function commit() {
            if (!ready) return;
            const requested = slider.value;
            if (Math.abs(requested - selectedValue) > 0.0001)
                studio.theme.setMotionOption(definition.key, requested);
            // Show the last accepted value if a file write failed. Later saved
            // settings notify selectedValue and update the handle normally.
            Qt.callLater(() => { if (!slider.pressed) slider.value = row.selectedValue; });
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
            Accessible.description: row.definition.description
            onPressedChanged: if (!pressed) row.commit()
            onMoved: if (!pressed) row.commit()
            background: Rectangle {
                x: slider.leftPadding
                y: (slider.height - height) / 2
                width: slider.availableWidth
                height: 6
                radius: 3
                color: studio.theme.tint
                Rectangle { width: slider.visualPosition * parent.width; height: parent.height; radius: 3; color: studio.theme.berry }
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
        Caption {
            text: row.definition.description
            Layout.leftMargin: 16
            Layout.rightMargin: 16
            Layout.bottomMargin: 14
        }
        Rectangle { Layout.fillWidth: true; Layout.leftMargin: 16; Layout.rightMargin: 16; height: 1; color: studio.theme.tint }
    }
    component ControlGroup: ColumnLayout {
        id: controlGroup
        required property string groupName
        Layout.fillWidth: true
        spacing: 8
        Caption { text: controlGroup.groupName; Accessible.role: Accessible.Heading }
        Group {
            theme: studio.theme
            Repeater {
                model: Recipes.controls.filter(control => control.group === controlGroup.groupName)
                MotionSlider { required property var modelData; definition: modelData }
            }
        }
    }

    Flickable {
        id: scroll
        objectName: "motionSettingsScroll"
        anchors.fill: parent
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
            ColumnLayout {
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
                Caption { text: "기본 리듬에 디저트 질감을 더해 나만의 움직임을 만드세요. 바꾼 값은 자동으로 저장됩니다." }
                Caption { visible: studio.theme.motionCustomized; text: "직접 맞춘 세부 값이 함께 적용되고 있습니다." }
            }
            MotionPreview {
                id: preview
                objectName: "motionPreview"
                theme: studio.theme
                Layout.fillWidth: true
            }
            Group {
                theme: studio.theme
                ListRow {
                    objectName: "studioAnimationsToggle"
                    theme: studio.theme
                    toggle: true
                    text: "애니메이션"
                    note: "끄면 즉시 바뀝니다. 고른 레시피는 보관됩니다."
                    current: studio.theme.animationsEnabled
                    onClicked: studio.theme.setOption("animationsEnabled", !current)
                }
                ListRow {
                    objectName: "studioReducedMotionToggle"
                    theme: studio.theme
                    toggle: true
                    text: "움직임 줄이기"
                    note: "이동과 반동을 줄여도 제스처는 그대로 쓸 수 있습니다."
                    current: studio.theme.reducedMotion
                    divider: false
                    onClicked: studio.theme.setOption("reducedMotion", !current)
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 10
                Heading { text: "1. 기본 리듬" }
                Caption { text: "각 플랫폼의 움직임에서 영감을 받은 시작점입니다." }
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
                            selected: studio.theme.motionBase === choice.id
                            onClicked: studio.theme.applyStyle(choice.id)
                        }
                    }
                }
            }
            ColumnLayout {
                objectName: "motionDessertSection"
                Layout.fillWidth: true
                spacing: 10
                Heading { text: "2. 디저트 질감" }
                Caption { text: "폭신함, 탄성, 여운을 더합니다. 기본 리듬과 자유롭게 섞어보세요." }
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= 600 ? 4 : 2
                    columnSpacing: 8
                    rowSpacing: 8
                    Repeater {
                        model: Recipes.desserts
                        ChoiceCard {
                            required property var modelData
                            choice: modelData
                            objectName: "motionDessert-" + choice.id
                            selected: studio.theme.motionDessert === choice.id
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
                Heading { text: "3. 내 손에 맞추기" }
                Caption { text: "슬라이더에서 손을 떼면 셸과 견본에 적용됩니다. 움직임 줄이기에서는 이동 관련 값이 보관됩니다." }
                Repeater {
                    model: Recipes.choices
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
                RowLayout {
                    objectName: "motionControlGroups"
                    Layout.fillWidth: true
                    spacing: 16
                    Repeater {
                        // Keep the columns independent: three/five and two/six
                        // controls make two balanced stacks without empty rows.
                        model: studio.width >= 720
                            ? [studio.groups.slice(0, 2), studio.groups.slice(2)] : [studio.groups]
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
                    ListRow {
                        objectName: "studioFadesToggle"
                        theme: studio.theme
                        text: "페이드"
                        note: "나타나고 사라질 때 투명도를 바꿉니다."
                        toggle: true
                        enabled: studio.theme.animationsEnabled
                        current: studio.theme.fades
                        onClicked: studio.theme.setOption("fades", !current)
                    }
                    ListRow {
                        objectName: "studioAmbientToggle"
                        theme: studio.theme
                        text: "작은 생동감"
                        note: "마스코트와 아일랜드의 은은한 움직임입니다."
                        toggle: true
                        enabled: studio.spatial
                        current: studio.theme.motionValue("ambientEnabled")
                        divider: false
                        onClicked: studio.theme.setMotionOption("ambientEnabled", !current)
                    }
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= 400 ? 2 : 1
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
                        text: "미리보기로 이동"
                        onClicked: { scroll.contentY = 0; preview.replay(); }
                    }
                }
            }
            ColumnLayout {
                objectName: "motionRecipeSection"
                Layout.fillWidth: true
                spacing: 12
                Heading { text: "나만의 레시피 보관함" }
                Caption { text: "네 가지까지 보관할 수 있습니다. 같은 이름으로 저장하면 그 레시피를 바꿉니다." }
                TextField {
                    id: recipeName
                    objectName: "motionRecipeName"
                    Layout.fillWidth: true
                    implicitHeight: 52
                    maximumLength: 40
                    placeholderText: "레시피 이름"
                    Accessible.name: "저장할 움직임 레시피 이름"
                    font.family: studio.theme.fontFamily
                    font.pixelSize: studio.theme.typeScale.control
                    color: studio.theme.ink
                    selectByMouse: true
                    background: Rectangle { radius: 16; color: studio.theme.card; border.width: recipeName.activeFocus ? 2 : 1; border.color: recipeName.activeFocus ? studio.theme.berry : studio.theme.tint }
                }
                TouchButton {
                    objectName: "motionSaveRecipe"
                    theme: studio.theme
                    Layout.fillWidth: true
                    text: "현재 조합 저장 (" + studio.theme.motionRecipes.length + "/4)"
                    enabled: recipeName.text.trim().length > 0
                    accent: true
                    onClicked: studio.theme.saveMotionRecipe(recipeName.text)
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= 640 ? 2 : 1
                    columnSpacing: 12
                    rowSpacing: 12
                    Repeater {
                        model: studio.theme.motionRecipes
                        Rectangle {
                            id: saved
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            implicitHeight: savedContent.implicitHeight + 32
                            radius: 20
                            color: studio.theme.card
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
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    TouchButton {
                                        objectName: "motionApplyRecipe-" + saved.index
                                        theme: studio.theme
                                        Layout.fillWidth: true
                                        text: "불러오기"
                                        onClicked: studio.theme.applyMotionRecipe(saved.index)
                                    }
                                    TouchButton {
                                        objectName: "motionRemoveRecipe-" + saved.index
                                        theme: studio.theme
                                        Layout.fillWidth: true
                                        text: "지우기"
                                        plain: true
                                        onClicked: studio.theme.removeMotionRecipe(saved.index)
                                    }
                                }
                            }
                        }
                    }
                }
                Caption { visible: studio.theme.motionRecipes.length === 0; text: "마음에 드는 조합을 찾으면 이름을 붙여 보관하세요." }
                TouchButton {
                    objectName: "motionResetAll"
                    theme: studio.theme
                    Layout.fillWidth: true
                    text: "마시멜로 기본 레시피로"
                    plain: true
                    onClicked: studio.theme.resetMotion()
                }
                Caption { text: "기본 레시피로 돌아가도 보관함, 움직임 줄이기, 색상과 글꼴은 유지됩니다." }
            }
        }
    }
}
