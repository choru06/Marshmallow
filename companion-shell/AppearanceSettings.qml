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
    property var notificationState: null
    readonly property bool moving: options.animationsEnabled && !options.reducedMotion
    property string selectedSection: "appearance"
    signal openMotionSettings()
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
        label: "꾸미기 영역"
        options: [["appearance", "모양"], ["widgets", "위젯"], ["island", "아일랜드"], ["profiles", "프리셋"]]
        current: settings.selectedSection
        onChosen: value => settings.selectedSection = value
    }

    Caption {
        objectName: "customizationSectionHelp"
        Layout.columnSpan: settings.columns
        wrapMode: Text.Wrap
        text: settings.selectedSection === "appearance" ? "완성된 테마로 시작하고, 직접 조합은 원할 때 열어 보세요."
            : settings.selectedSection === "widgets" ? "위젯은 바탕 화면에 놓는 시계·달력·할 일 같은 카드입니다."
            : settings.selectedSection === "island" ? "아일랜드는 화면 위쪽에서 타이머·음악처럼 진행 중인 일을 보여 줍니다."
            : "프리셋은 이름을 붙여 저장한 꾸밈입니다. 모양과 위젯·아일랜드 구성을 함께 불러옵니다."
        Accessible.role: Accessible.StaticText
    }

    ThemeStudio {
        visible: settings.selectedSection === "appearance"
        theme: settings.theme
        blurAvailable: settings.blurAvailable
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
        onOpenProfiles: settings.selectedSection = "profiles"
    }

    ColumnLayout {
        visible: settings.selectedSection === "appearance"
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.alignment: Qt.AlignTop
        spacing: 20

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
            Segmented {
                objectName: "pressResponse"
                theme: settings.theme
                Layout.fillWidth: true
                label: "누를 때의 반응"
                options: [["classic", "기본"], ["squish", "말랑"], ["lift", "둥실"], ["tilt", "갸웃"]]
                current: settings.options.pressResponse
                onChosen: value => settings.theme.setOption("pressResponse", value)
            }
            Caption {
                text: !settings.moving || settings.options.motionDistance === 0 || settings.options.motionStrength === 0
                    ? "움직임을 줄였을 때는 위치와 모양이 움직이지 않습니다. 고른 반응은 기억해 두어요."
                    : "버튼을 누를 때 살짝 말랑해지거나 떠오르거나 고개를 기울여요. 테마를 바꿔도 이 선택은 유지됩니다."
                wrapMode: Text.Wrap
                Accessible.role: Accessible.StaticText
            }
            InteractionPreview {
                theme: settings.theme
                Layout.fillWidth: true
            }
            Group {
                theme: settings.theme
                ListRow {
                    objectName: "openMotionSettings"
                    theme: settings.theme
                    text: "디저트 모션 스튜디오"
                    note: "움직임 스타일·디저트 질감·나만의 레시피"
                    symbol: "preferences-desktop-color"
                    onClicked: settings.openMotionSettings()
                }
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
                    divider: false
                    onClicked: settings.theme.toggleOption("reducedMotion")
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
                    current: settings.options.dockAutoHide
                    onClicked: settings.theme.toggleOption("dockAutoHide")
                }
                ListRow {
                    objectName: "shellNotificationsToggle"
                    theme: settings.theme
                    toggle: true
                    text: "알림을 셸에서 표시"
                    note: settings.notificationState && settings.notificationState.message
                        ? settings.notificationState.message : "Plasma 알림 위젯을 대신합니다"
                    current: settings.notificationState ? settings.notificationState.shellEnabled : settings.options.shellNotifications
                    enabled: !settings.notificationState || (!settings.notificationState.busy && !settings.notificationState.preparing)
                    onClicked: settings.switchNotifier(!current)
                }
                TouchButton {
                    objectName: "retryNotificationRestore"
                    theme: settings.theme
                    width: parent.width
                    visible: !!settings.notificationState && settings.notificationState.recoveryNeeded
                    enabled: visible && !settings.notificationState.busy
                    text: "이전 알림 방식 복구 다시 시도"
                    onClicked: settings.notificationState.retryRestore()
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
