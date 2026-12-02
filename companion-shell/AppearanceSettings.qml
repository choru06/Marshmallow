pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Looks on the left, behaviour on the right. On a narrow sheet the two stack.
GridLayout {
    id: settings
    required property var theme
    property bool blurAvailable: false
    signal switchNotifier(bool toShell)
    readonly property bool moving: theme.animationsEnabled && !theme.reducedMotion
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

    ColumnLayout {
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
                        readonly property bool chosen: settings.theme.flavour === modelData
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
                current: settings.theme.appearanceMode
                onChosen: value => settings.theme.setOption("appearanceMode", value)
            }
            Caption {
                visible: settings.theme.appearanceMode === "evening"
                text: "저녁 7시부터 아침 7시까지 어둡게 표시합니다."
                wrapMode: Text.Wrap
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
                current: settings.theme.material
                onChosen: value => settings.theme.setOption("material", value)
            }
            Group {
                theme: settings.theme
                visible: settings.theme.material === "translucent"
                AdjustRow {
                    theme: settings.theme
                    title: "불투명도"
                    keyName: "opacityPercent"
                    value: settings.theme.opacityPercent
                    minimum: 82
                    maximum: 96
                    increment: 2
                    unit: "%"
                    divider: false
                    onSettled: amount => settings.theme.setOption("opacityPercent", amount)
                }
            }
            Caption {
                visible: settings.theme.material === "translucent" && !settings.blurAvailable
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
                current: settings.theme.fontChoice
                onChosen: value => settings.theme.setOption("fontChoice", value)
            }
        }
    }

    ColumnLayout {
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
                    current: settings.theme.animationsEnabled
                    onClicked: settings.theme.setOption("animationsEnabled", !current)
                }
                ListRow {
                    objectName: "reducedMotionToggle"
                    theme: settings.theme
                    toggle: true
                    text: "움직임 줄이기"
                    note: "이동과 반동 없이 페이드만 남깁니다"
                    enabled: settings.theme.animationsEnabled
                    current: settings.theme.reducedMotion
                    onClicked: settings.theme.setOption("reducedMotion", !current)
                }
                AdjustRow {
                    theme: settings.theme
                    enabled: settings.theme.animationsEnabled
                    title: "속도"
                    keyName: "speed"
                    value: settings.theme.speed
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
                    value: settings.theme.motionStrength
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
                    value: settings.theme.motionDistance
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
            Caption { text: "터치" }
            Group {
                theme: settings.theme
                ListRow {
                    objectName: "touchGesturesToggle"
                    theme: settings.theme
                    toggle: true
                    text: "스와이프 제스처"
                    note: "독·패널·앱 분류·알림을 밀어서 조작합니다"
                    current: settings.theme.touchGesturesEnabled
                    divider: false
                    onClicked: settings.theme.setOption("touchGesturesEnabled", !current)
                }
            }
            Caption {
                text: "움직임을 줄여도 제스처는 사용할 수 있습니다. 모든 동작은 버튼으로도 할 수 있습니다."
                wrapMode: Text.Wrap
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
                    current: settings.theme.dockAutoHide
                    onClicked: settings.theme.setOption("dockAutoHide", !current)
                }
                ListRow {
                    objectName: "desktopWidgetToggle"
                    theme: settings.theme
                    toggle: true
                    text: "바탕 화면 카드"
                    note: "시각과 마시멜로를 바탕 화면에 둡니다"
                    current: settings.theme.desktopWidget
                    onClicked: settings.theme.setOption("desktopWidget", !current)
                }
                ListRow {
                    objectName: "shellNotificationsToggle"
                    theme: settings.theme
                    toggle: true
                    text: "알림을 셸에서 표시"
                    note: "Plasma 알림 위젯을 대신합니다"
                    current: settings.theme.shellNotifications
                    onClicked: settings.switchNotifier(!current)
                }
                ListRow {
                    objectName: "styleAppsToggle"
                    theme: settings.theme
                    toggle: true
                    text: "지원 앱에도 테마 사용"
                    current: settings.theme.styleApps
                    onClicked: settings.theme.setOption("styleApps", !current)
                }
                ListRow {
                    objectName: "roundedEdgesToggle"
                    theme: settings.theme
                    toggle: true
                    text: "화면 모서리 둥글게"
                    current: settings.theme.roundedEdges
                    onClicked: settings.theme.setOption("roundedEdges", !current)
                }
                AdjustRow {
                    theme: settings.theme
                    enabled: settings.theme.roundedEdges
                    title: "모서리 반경"
                    keyName: "edgeRadius"
                    value: settings.theme.edgeRadius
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
}
