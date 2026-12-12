pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import "SettingsSchema.js" as Schema
import "ThemeCatalog.js" as Catalog

ColumnLayout {
    id: settings
    Layout.preferredWidth: 1
    required property var theme
    property var options: theme.editingOptions
    property var editOption: (key,value) => theme.setOption(key,value)
    property var editRole: (role,value) => theme.setSurfaceMaterial(role,value)
    readonly property var materialChoices: [{id: "inherit", name: "전체와 같게"}].concat(theme.materialCatalog)
    property bool opticsOpen: false
    property string opticsRole: "panel"
    function setOptic(role, key, amount) {
        const values = Schema.normalizeSurfaceOptics(options.surfaceOptics);
        values[role][key] = amount;
        editOption("surfaceOptics", values);
    }
    function setRoleRadius(role, value) {
        const values = Schema.normalizeSurfaceRadii(options.surfaceRadii);
        values[role] = value;
        editOption("surfaceRadii",values);
    }
    spacing: 10

    Text {
        Layout.fillWidth: true
        text: "부위별 재질"
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: settings.theme.fontFamily
        font.variableAxes: settings.theme.fontAxes(Font.Bold)
        font.weight: Font.Bold
        font.pixelSize: 17
        color: settings.theme.ink
        Accessible.role: Accessible.Heading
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
                onActivated: settings.editRole(role.modelData.id, currentValue)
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
                    font.family: settings.theme.fontFamily
                    font.pixelSize: 22
                    color: settings.theme.berry
                }
                background: Rectangle {
                    radius: Catalog.controlRadius(settings.theme)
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
                        radius: Math.min(height / 2, Math.max(0, choice.popup.background.radius - choice.popup.padding))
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
                        radius: Math.min(height / 2, settings.theme.radius)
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
        baseHeight: 48
        Layout.fillWidth: true
        text: "전체 재질 따르기"
        label: "모든 부위가 전체 재질을 따르도록 되돌리기"
        enabled: {
            const overrides = settings.options.surfaceMaterials || {};
            return ["panel", "dock", "widget", "control"].some(role => overrides[role] && overrides[role] !== "inherit");
        }
        onClicked: settings.editOption("surfaceMaterials", {panel: "inherit", dock: "inherit", widget: "inherit", control: "inherit"})
    }

    TouchButton {
        objectName: "toggleRoleOptics"
        theme: settings.theme
        baseHeight: 48
        Layout.fillWidth: true
        text: settings.opticsOpen ? "부위별 마감·형태 닫기" : "부위별 마감·형태 조정"
        label: settings.opticsOpen ? "부위별 광택·질감 닫기" : "부위별 광택·질감 조정"
        onClicked: settings.opticsOpen = !settings.opticsOpen
    }
    Loader {
        Layout.fillWidth: true
        active: settings.opticsOpen
        visible: active
        sourceComponent: OpticsEditor {}
    }
    component OpticsEditor: ColumnLayout {
        Layout.fillWidth: true
        spacing: 8
        Segmented {
            objectName: "roleOpticsRole"
            theme: settings.theme
            Layout.fillWidth: true
            label: "마감과 형태를 바꿀 부위"
            options: [["panel","패널"],["dock","독"],["widget","위젯"],["control","버튼"]]
            current: settings.opticsRole
            onChosen: value => settings.opticsRole = value
        }
        Repeater {
            model: [{key:"glossStrength",title:"광택"},{key:"textureStrength",title:"질감"}]
            ColumnLayout {
                id: channel
                required property var modelData
                Layout.fillWidth: true
                readonly property var local: settings.options.surfaceOptics && settings.options.surfaceOptics[settings.opticsRole]
                readonly property int overrideAmount: local && typeof local[modelData.key] === "number" ? local[modelData.key] : -1
                readonly property real effectiveAmount: Catalog.opticalStrength(settings.options,settings.opticsRole,modelData.key,
                    modelData.key === "glossStrength" ? 60 : 45)
                TouchButton {
                    objectName: "inheritRoleOptics_" + channel.modelData.key
                    theme: settings.theme
                    baseHeight: 48
                    Layout.fillWidth: true
                    text: channel.modelData.title + (channel.overrideAmount < 0 ? " · 전체와 같게" : " · 직접 조정")
                    label: text + " 전환"
                    onClicked: settings.setOptic(settings.opticsRole,channel.modelData.key,
                        channel.overrideAmount < 0 ? channel.effectiveAmount : -1)
                }
                AdjustRow {
                    theme: settings.theme
                    title: channel.modelData.title
                    keyName: "surfaceOptic_" + settings.opticsRole + "_" + channel.modelData.key
                    value: channel.effectiveAmount
                    enabled: channel.overrideAmount >= 0
                    minimum: 0
                    maximum: 100
                    increment: 5
                    unit: "%"
                    onSettled: amount => settings.setOptic(settings.opticsRole,channel.modelData.key,amount)
                }
            }
        }
        TouchButton {
            theme: settings.theme
            baseHeight: 48
            Layout.fillWidth: true
            text: "광택·질감 초기화"
            label: "모든 부위의 광택·질감 초기화"
            enabled: {
                const values = settings.options.surfaceOptics || {};
                return Object.keys(values).some(role => values[role].glossStrength >= 0 || values[role].textureStrength >= 0);
            }
            onClicked: settings.editOption("surfaceOptics",Schema.normalizeSurfaceOptics({}))
        }
        ColumnLayout {
            id: shape
            Layout.fillWidth: true
            readonly property int localRadius: settings.options.surfaceRadii
                ? settings.options.surfaceRadii[settings.opticsRole] : -1
            readonly property real effectiveRadius: Catalog.roleRadius(settings.options,settings.opticsRole,
                settings.options.surfaceRoundness)
            TouchButton {
                objectName: "inheritRoleRadius"
                theme: settings.theme
                Layout.fillWidth: true
                text: "둥글기" + (shape.localRadius < 0 ? " · 전체와 같게" : " · 직접 조정")
                label: text + " 전환"
                onClicked: settings.setRoleRadius(settings.opticsRole,shape.localRadius < 0 ? shape.effectiveRadius : -1)
            }
            AdjustRow {
                theme: settings.theme
                title: "기본 둥글기"
                keyName: "surfaceRadius_" + settings.opticsRole
                value: shape.effectiveRadius
                enabled: shape.localRadius >= 0
                minimum: 8
                maximum: 40
                increment: 2
                unit: " px"
                onSettled: amount => settings.setRoleRadius(settings.opticsRole,amount)
            }
            Text {
                Layout.fillWidth: true
                text: "원형 버튼과 전체 화면은 고유한 형태를 유지해요."
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                font.family: settings.theme.fontFamily
                font.pixelSize: settings.theme.typeScale.caption + 1
                color: settings.theme.secondary
            }
            TouchButton {
                objectName: "resetRoleRadii"
                theme: settings.theme
                Layout.fillWidth: true
                text: "모든 부위의 둥글기 초기화"
                label: text
                enabled: Object.values(settings.options.surfaceRadii || {}).some(value => value >= 0)
                onClicked: settings.editOption("surfaceRadii",Schema.normalizeSurfaceRadii({}))
            }
        }
    }
}
