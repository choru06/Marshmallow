pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "motion.js" as Recipes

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
    readonly property string motionSummary: {
        const base = Recipes.bases.find(item => item.id === options.motionBase);
        const dessert = Recipes.desserts.find(item => item.id === options.motionDessert);
        return (base ? base.label : "") + " × " + (dessert ? dessert.label : "");
    }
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

    ThemeStudio {
        visible: settings.selectedSection === "appearance"
        theme: settings.theme
        blurAvailable: settings.blurAvailable
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
        onOpenProfiles: {
            settings.selectedSection = "profiles";
            Qt.callLater(presets.focusName);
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
            InteractionPreview {
                theme: settings.theme
                Layout.fillWidth: true
            }
            Caption {
                objectName: "pressResponseStill"
                visible: !settings.moving || settings.options.motionDistance === 0 || settings.options.motionStrength === 0
                text: "움직임이 꺼져 있거나 줄어 있어 누름 반응이 보이지 않습니다."
                wrapMode: Text.Wrap
                Accessible.role: Accessible.StaticText
            }
            Group {
                theme: settings.theme
                ListRow {
                    objectName: "animationsToggle"
                    theme: settings.theme
                    toggle: true
                    text: "애니메이션"
                    current: settings.options.animationsEnabled
                    onClicked: settings.theme.toggleOption("animationsEnabled")
                }
                ListRow {
                    objectName: "reducedMotionToggle"
                    theme: settings.theme
                    toggle: true
                    text: "움직임 줄이기"
                    note: "이동과 반동 없이 페이드만"
                    enabled: settings.options.animationsEnabled
                    current: settings.options.reducedMotion
                    onClicked: settings.theme.toggleOption("reducedMotion")
                }
                ListRow {
                    objectName: "openMotionSettings"
                    theme: settings.theme
                    text: "모션 스튜디오"
                    note: settings.motionSummary
                    divider: false
                    onClicked: settings.openMotionSettings()
                }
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
            Caption { text: "화면" }
            Group {
                theme: settings.theme
                ListRow {
                    objectName: "touchGesturesToggle"
                    theme: settings.theme
                    toggle: true
                    text: "스와이프 제스처"
                    note: "독·패널·알림을 밀어서 열고 닫기"
                    // Read and flip the pending value, so a second tap during a write is not lost.
                    current: settings.options.touchGesturesEnabled
                    onClicked: settings.theme.toggleOption("touchGesturesEnabled")
                }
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
                        ? settings.notificationState.message : "Plasma 알림 대신 사용"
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
                    divider: settings.options.roundedEdges
                    onClicked: settings.theme.toggleOption("roundedEdges")
                }
                AdjustRow {
                    theme: settings.theme
                    visible: settings.options.roundedEdges
                    title: "반경"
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
        id: presets
        visible: settings.selectedSection === "profiles"
        theme: settings.theme
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
    }

}
