pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Looks on the left, behaviour on the right. On a narrow sheet the two stack.
GridLayout {
    id: settings
    required property var theme
    readonly property var options: theme.editingOptions
    property bool blurAvailable: false
    signal switchNotifier(bool toShell)
    readonly property bool moving: options.animationsEnabled && !options.reducedMotion
    property string selectedSection: "appearance"
    columns: width >= 620 ? 2 : 1
    columnSpacing: 28
    rowSpacing: 20

    component Caption: Text {
        Layout.fillWidth: true
        Layout.leftMargin: 4
        font.family: settings.theme.fontFamily
        font.variableAxes: settings.theme.fontAxes(Font.Normal)
        font.pixelSize: settings.theme.typeScale.caption + 1
        color: settings.theme.secondary
        Accessible.role: Accessible.Heading
    }
    component Section: ColumnLayout {
        Layout.fillWidth: true
        spacing: 10
    }

    Segmented {
        objectName: "customizationSections"
        theme: settings.theme
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
        label: "커스터마이징 영역"
        options: [["appearance", "모양"], ["widgets", "위젯"], ["island", "아일랜드"], ["profiles", "프리셋"]]
        current: settings.selectedSection
        onChosen: value => settings.selectedSection = value
    }

    ColumnLayout {
        visible: settings.selectedSection === "appearance"
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.alignment: Qt.AlignTop
        spacing: 20

        Section {
            Caption { text: "색상" }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 320 ? 4 : 2
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: settings.theme.flavours
                    Button {
                        id: swatch
                        required property string modelData
                        readonly property var sample: settings.theme.palettes[modelData]
                        readonly property bool chosen: settings.options.flavour === modelData
                        objectName: "colour" + modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: 96
                        focusPolicy: Qt.StrongFocus
                        Accessible.name: sample.name
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: chosen
                        onClicked: settings.theme.setOption("flavour", modelData)
                        background: Rectangle {
                            radius: 20
                            color: swatch.down || swatch.visualFocus ? settings.theme.pressed : swatch.sample.card
                            border.width: swatch.chosen ? 2 : 0
                            border.color: swatch.sample.berry
                        }
                        contentItem: Item {
                            Column {
                                anchors.centerIn: parent
                                spacing: 10
                                Item {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    width: 46
                                    height: 28
                                    Rectangle { width: 28; height: 28; radius: 14; color: swatch.sample.tint }
                                    Rectangle { x: 18; width: 28; height: 28; radius: 14; color: swatch.sample.berry }
                                }
                                Text {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    text: swatch.sample.name
                                    color: swatch.sample.ink
                                    font.family: settings.theme.fontFamily
                                    font.variableAxes: settings.theme.fontAxes(swatch.chosen ? Font.Bold : Font.Normal)
                                    font.weight: swatch.chosen ? Font.Bold : Font.Normal
                                    font.pixelSize: settings.theme.typeScale.caption + 1
                                }
                            }
                        }
                    }
                }
            }
        }
        Section {
            Caption { text: "화면 모드" }
            Segmented {
                objectName: "appearanceMode"
                theme: settings.theme
                Layout.fillWidth: true
                label: "화면 모드"
                options: [["system", "시스템"], ["light", "밝게"], ["dark", "어둡게"], ["evening", "저녁에"]]
                current: settings.options.appearanceMode
                onChosen: value => settings.theme.setOption("appearanceMode", value)
            }
            Caption {
                visible: settings.options.appearanceMode === "evening"
                text: settings.options.nightStartHour === settings.options.nightEndHour
                    ? "시작과 끝이 같으면 자동으로 어두워지지 않습니다."
                    : settings.options.nightStartHour + "시부터 " + settings.options.nightEndHour + "시까지 어둡게 표시합니다."
                wrapMode: Text.Wrap
            }
            Group {
                theme: settings.theme
                visible: settings.options.appearanceMode === "evening"
                AdjustRow {
                    theme: settings.theme
                    title: "시작 시각"
                    keyName: "nightStartHour"
                    value: settings.options.nightStartHour
                    minimum: 0
                    maximum: 23
                    increment: 1
                    unit: "시"
                    onSettled: amount => settings.theme.setOption("nightStartHour", amount)
                }
                AdjustRow {
                    theme: settings.theme
                    title: "끝 시각"
                    keyName: "nightEndHour"
                    value: settings.options.nightEndHour
                    minimum: 0
                    maximum: 23
                    increment: 1
                    unit: "시"
                    divider: false
                    onSettled: amount => settings.theme.setOption("nightEndHour", amount)
                }
            }
            Caption {
                visible: settings.theme.requestedDark && !settings.theme.isDark
                text: "어두운 색상 파일을 읽을 수 없어 밝은 색상을 사용합니다."
                wrapMode: Text.Wrap
            }
        }
        Section {
            Caption { text: "표면 재질" }
            Segmented {
                objectName: "material"
                theme: settings.theme
                Layout.fillWidth: true
                label: "표면 재질"
                options: [["milk", "우유빛"], ["wallpaper", "배경빛"], ["translucent", "반투명"]]
                current: settings.options.material
                onChosen: value => settings.theme.setOption("material", value)
            }
            Group {
                theme: settings.theme
                visible: settings.options.material === "translucent"
                AdjustRow {
                    theme: settings.theme
                    title: "불투명도"
                    keyName: "opacityPercent"
                    value: settings.options.opacityPercent
                    minimum: 82
                    maximum: 96
                    increment: 2
                    unit: "%"
                    divider: false
                    onSettled: amount => settings.theme.setOption("opacityPercent", amount)
                }
            }
            Caption {
                visible: settings.options.material === "translucent" && !settings.blurAvailable
                text: "이 화면에서는 배경빛으로 표시합니다."
                wrapMode: Text.Wrap
            }
        }
        Section {
            Caption { text: "글꼴" }
            Segmented {
                objectName: "fontChoice"
                theme: settings.theme
                Layout.fillWidth: true
                label: "글꼴"
                options: [["rounded", "둥근 글꼴"], ["suit", "SUIT"], ["system", "시스템"]]
                current: settings.options.fontChoice
                onChosen: value => settings.theme.setOption("fontChoice", value)
            }
        }
    }

    ColumnLayout {
        visible: settings.selectedSection === "appearance"
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.alignment: Qt.AlignTop
        spacing: 20

        Section {
            Caption { text: "움직임" }
            Group {
                theme: settings.theme
                ListRow {
                    objectName: "animationsToggle"
                    theme: settings.theme
                    toggle: true
                    text: "애니메이션"
                    note: "끄면 모든 전환이 바로 끝납니다"
                    current: settings.options.animationsEnabled
                    onClicked: settings.theme.toggleOption("animationsEnabled")
                }
                ListRow {
                    objectName: "reducedMotionToggle"
                    theme: settings.theme
                    toggle: true
                    text: "움직임 줄이기"
                    note: "이동과 반동 없이 페이드만 남깁니다"
                    enabled: settings.options.animationsEnabled
                    current: settings.options.reducedMotion
                    onClicked: settings.theme.toggleOption("reducedMotion")
                }
                AdjustRow {
                    theme: settings.theme
                    enabled: settings.options.animationsEnabled
                    title: "속도"
                    keyName: "speed"
                    value: settings.options.speed
                    minimum: 0.5
                    maximum: 2
                    increment: 0.25
                    unit: "배"
                    onSettled: amount => settings.theme.setOption("speed", amount)
                }
                AdjustRow {
                    theme: settings.theme
                    enabled: settings.moving
                    title: "눌림 강도"
                    keyName: "motionStrength"
                    value: settings.options.motionStrength
                    minimum: 0
                    maximum: 2
                    increment: 0.25
                    unit: "배"
                    onSettled: amount => settings.theme.setOption("motionStrength", amount)
                }
                AdjustRow {
                    theme: settings.theme
                    enabled: settings.moving
                    title: "이동 거리"
                    keyName: "motionDistance"
                    value: settings.options.motionDistance
                    minimum: 0
                    maximum: 24
                    increment: 4
                    unit: "px"
                    divider: false
                    onSettled: amount => settings.theme.setOption("motionDistance", amount)
                }
            }
        }
        Section {
            Caption { text: "화면" }
            Group {
                theme: settings.theme
                ListRow {
                    objectName: "dockAutoHideToggle"
                    theme: settings.theme
                    toggle: true
                    text: "독 자동 숨기기"
                    current: settings.options.dockAutoHide
                    onClicked: settings.theme.toggleOption("dockAutoHide")
                }
                ListRow {
                    objectName: "shellNotificationsToggle"
                    theme: settings.theme
                    toggle: true
                    text: "알림을 셸에서 표시"
                    note: "Plasma 알림 위젯을 대신합니다"
                    current: settings.options.shellNotifications
                    onClicked: settings.switchNotifier(!current)
                }
                ListRow {
                    objectName: "styleAppsToggle"
                    theme: settings.theme
                    toggle: true
                    text: "지원 앱에도 테마 사용"
                    current: settings.options.styleApps
                    onClicked: settings.theme.toggleOption("styleApps")
                }
                ListRow {
                    objectName: "roundedEdgesToggle"
                    theme: settings.theme
                    toggle: true
                    text: "화면 모서리 둥글게"
                    current: settings.options.roundedEdges
                    onClicked: settings.theme.toggleOption("roundedEdges")
                }
                AdjustRow {
                    theme: settings.theme
                    enabled: settings.options.roundedEdges
                    title: "모서리 반경"
                    keyName: "edgeRadius"
                    value: settings.options.edgeRadius
                    minimum: 0
                    maximum: 48
                    increment: 4
                    unit: "px"
                    divider: false
                    onSettled: amount => settings.theme.setOption("edgeRadius", amount)
                }
            }
        }
    }
    AccentSettings {
        visible: settings.selectedSection === "appearance"
        theme: settings.theme
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
    }
    WidgetSettings {
        visible: settings.selectedSection === "widgets"
        theme: settings.theme
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
    }
    IslandSettings {
        visible: settings.selectedSection === "island"
        theme: settings.theme
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
    }
    PresetSettings {
        visible: settings.selectedSection === "profiles"
        theme: settings.theme
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
    }

}
