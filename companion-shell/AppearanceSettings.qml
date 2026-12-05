pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "motion.js" as Recipes
import "SettingsSchema.js" as SettingsSchema

// Looks on the left, behaviour on the right. On a narrow sheet the two stack.
GridLayout {
    id: settings
    required property var theme
    property bool blurAvailable: false
    signal switchNotifier(bool toShell)
    property var notificationState: null
    // Do not read a live Config binding while a hidden page is being built.
    // A published snapshot is copied by reference after completion and then
    // updated by the change signal, outside the child bindings' evaluations.
    property var optionsSnapshot: SettingsSchema.normalize({})
    property bool optionsReady: false
    function refreshOptions() {
        if (optionsReady && theme && theme.editingOptions)
            optionsSnapshot = theme.editingOptions;
    }
    Component.onCompleted: {
        optionsReady = true;
        refreshOptions();
    }
    onThemeChanged: refreshOptions()
    Connections {
        target: settings.theme
        ignoreUnknownSignals: true
        function onEditingOptionsChanged() { settings.refreshOptions(); }
    }
    readonly property bool moving: optionsSnapshot.animationsEnabled && !optionsSnapshot.reducedMotion
    property string selectedSection: "appearance"
    // Sections are built the first time they are shown and then kept (with
    // their state, such as a preset's undo), so opening 위젯 or 프리셋 does
    // not first build the whole theme studio.
    property var visitedSections: ({})
    function sectionVisited(name) {
        if (selectedSection === name || visitedSections[name] === true) return true;
        return false;
    }
    onSelectedSectionChanged: {
        if (visitedSections[selectedSection] === true) return;
        const next = Object.assign({}, visitedSections);
        next[selectedSection] = true;
        visitedSections = next;
    }
    readonly property string motionSummary: {
        const base = Recipes.bases.find(item => item.id === optionsSnapshot.motionBase);
        const dessert = Recipes.desserts.find(item => item.id === optionsSnapshot.motionDessert);
        return (base ? base.label : "") + " × " + (dessert ? dessert.label : "");
    }
    signal openMotionSettings()
    columns: width >= 620 ? 2 : 1
    columnSpacing: 28
    rowSpacing: 20

    // Shown only while the settings file could not be used. Nothing is written
    // until the user picks one of these; both keep the problem file as a copy.
    component RecoveryLine: Text {
        required property var theme
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: theme.ink
        font.family: theme.fontFamily
        font.variableAxes: theme.fontAxes(Font.Normal)
        font.pixelSize: theme.typeScale.caption + 1
    }
    component SettingsRecovery: Rectangle {
        id: card
        objectName: "settingsRecovery"
        required property var theme
        readonly property bool needed: theme.settingsQuarantined === true
        // The second tap within a few seconds confirms starting over.
        property bool confirmFresh: false
        visible: needed
        Layout.fillWidth: true
        implicitHeight: needed ? column.implicitHeight + 32 : 0
        radius: Math.max(4, Math.min(theme.radius, 20))
        color: theme.card
        border.width: 2
        border.color: theme.berry
        onNeededChanged: confirmFresh = false
        Timer { id: confirmTimeout; interval: 5000; onTriggered: card.confirmFresh = false }

        ColumnLayout {
            id: column
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 16
            spacing: 10
            Text {
                Layout.fillWidth: true
                text: "설정 파일 복구"
                textFormat: Text.PlainText
                color: card.theme.berry
                font.family: card.theme.fontFamily
                font.variableAxes: card.theme.fontAxes(Font.Bold)
                font.pixelSize: card.theme.typeScale.control
                font.bold: true
                Accessible.role: Accessible.Heading
            }
            RecoveryLine {
                theme: card.theme
                objectName: "settingsRecoveryProblem"
                text: card.needed ? card.theme.settingsMessage || card.theme.problemMessage(card.theme.settingsProblem) : ""
                Accessible.role: Accessible.AlertMessage
            }
            RecoveryLine {
                theme: card.theme
                text: "지금 보이는 모양은 기본값입니다. 메모·할 일·고정한 앱·프리셋은 원래 파일 안에 그대로 있습니다."
                color: card.theme.secondary
            }
            RecoveryLine {
                theme: card.theme
                text: card.needed ? "파일 위치: " + card.theme.settingsPath : ""
                color: card.theme.secondary
                wrapMode: Text.WrapAnywhere
            }
            RecoveryLine {
                theme: card.theme
                visible: card.theme.lastGoodAvailable === true
                text: "마지막으로 정상 저장된 백업" + (card.theme.lastGoodSavedAt ? " (" + card.theme.lastGoodSavedAt + ")" : "")
                      + "이 있습니다. 되살리면 문제가 있던 파일은 옆에 따로 보관합니다."
            }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    objectName: "restoreLastGood"
                    theme: card.theme
                    visible: card.theme.lastGoodAvailable === true
                    text: "백업 되살리기"
                    label: "마지막으로 정상 저장된 설정 백업 되살리기"
                    accent: true
                    enabled: !card.theme.rescueBusy
                    onClicked: card.theme.restoreLastGood()
                }
                TouchButton {
                    objectName: "startFresh"
                    theme: card.theme
                    text: card.confirmFresh ? "정말 새로 시작" : "기본값으로 새로 시작"
                    label: card.confirmFresh ? "문제가 있던 파일을 따로 보관하고 기본값으로 새로 시작하기, 확인"
                                             : "문제가 있던 파일을 따로 보관하고 기본값으로 새로 시작하기"
                    strong: card.confirmFresh
                    enabled: !card.theme.rescueBusy
                    onClicked: {
                        if (!card.confirmFresh) {
                            card.confirmFresh = true;
                            confirmTimeout.restart();
                            return;
                        }
                        card.confirmFresh = false;
                        confirmTimeout.stop();
                        card.theme.startFresh();
                    }
                }
            }
            RecoveryLine {
                theme: card.theme
                text: "직접 고치려면 셸을 끈 뒤 위 파일을 편집기로 열어 고치고 다시 시작하세요."
                color: card.theme.secondary
            }
        }
    }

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

    // An unreadable settings file comes first: nothing below can be saved until then.
    SettingsRecovery {
        theme: settings.theme
        Layout.columnSpan: settings.columns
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

    Loader {
        objectName: "themeStudioSection"
        visible: settings.selectedSection === "appearance"
        active: settings.sectionVisited("appearance")
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
        sourceComponent: ThemeStudio {
            theme: settings.theme
            blurAvailable: settings.blurAvailable
            onOpenProfiles: {
                settings.selectedSection = "profiles";
                Qt.callLater(() => { if (presets.item) presets.item.focusName(); });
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
                current: settings.optionsSnapshot.pressResponse
                onChosen: value => settings.theme.setOption("pressResponse", value)
            }
            InteractionPreview {
                theme: settings.theme
                Layout.fillWidth: true
            }
            Caption {
                objectName: "pressResponseStill"
                visible: !settings.moving || settings.optionsSnapshot.motionDistance === 0 || settings.optionsSnapshot.motionStrength === 0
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
                    current: settings.optionsSnapshot.animationsEnabled
                    onClicked: settings.theme.toggleOption("animationsEnabled")
                }
                ListRow {
                    objectName: "reducedMotionToggle"
                    theme: settings.theme
                    toggle: true
                    text: "움직임 줄이기"
                    note: "이동과 반동 없이 페이드만"
                    enabled: settings.optionsSnapshot.animationsEnabled
                    current: settings.optionsSnapshot.reducedMotion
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
                current: settings.optionsSnapshot.fontChoice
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
                    current: settings.optionsSnapshot.touchGesturesEnabled
                    onClicked: settings.theme.toggleOption("touchGesturesEnabled")
                }
                ListRow {
                    objectName: "dockAutoHideToggle"
                    theme: settings.theme
                    toggle: true
                    text: "독 자동 숨기기"
                    current: settings.optionsSnapshot.dockAutoHide
                    onClicked: settings.theme.toggleOption("dockAutoHide")
                }
                ListRow {
                    objectName: "shellNotificationsToggle"
                    theme: settings.theme
                    toggle: true
                    text: "알림을 셸에서 표시"
                    note: settings.notificationState && settings.notificationState.message
                        ? settings.notificationState.message : "Plasma 알림 대신 사용"
                    current: settings.notificationState ? settings.notificationState.shellEnabled : settings.optionsSnapshot.shellNotifications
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
                    current: settings.optionsSnapshot.styleApps
                    onClicked: settings.theme.toggleOption("styleApps")
                }
                ListRow {
                    objectName: "roundedEdgesToggle"
                    theme: settings.theme
                    toggle: true
                    text: "화면 모서리 둥글게"
                    current: settings.optionsSnapshot.roundedEdges
                    divider: settings.optionsSnapshot.roundedEdges
                    onClicked: settings.theme.toggleOption("roundedEdges")
                }
                AdjustRow {
                    theme: settings.theme
                    enabled: settings.optionsSnapshot.roundedEdges
                    title: "반경"
                    keyName: "edgeRadius"
                    value: settings.optionsSnapshot.edgeRadius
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
    ColumnLayout {
        visible: settings.selectedSection === "appearance"
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
        spacing: 8
        Caption { text: "그래픽 품질" }
        Segmented {
            objectName: "graphicsQuality"
            theme: settings.theme
            Layout.fillWidth: true
            label: "그래픽 품질"
            options: [["simple", "간소화"], ["balanced", "균형"], ["detail", "정밀"]]
            current: settings.optionsSnapshot.graphicsQuality || "balanced"
            onChosen: value => settings.theme.setOption("graphicsQuality", value)
        }
        Group {
            theme: settings.theme
            ListRow {
                objectName: "graphicsOnBatteryToggle"
                theme: settings.theme
                toggle: true
                text: "배터리 사용 시 간소화"
                note: settings.theme.graphicsOnBattery === true && settings.theme.onBatteryPower === true
                    ? "현재 간소화 적용 중" : "전원 연결 시 선택한 품질로 복귀"
                current: settings.optionsSnapshot.graphicsOnBattery === true
                divider: false
                onClicked: settings.theme.toggleOption("graphicsOnBattery")
            }
        }
        Caption {
            text: "간소화는 장식과 그림자 래스터를 쉬게 합니다. 균형은 기존 품질, 정밀은 크기가 바뀔 때 더 자주 갱신합니다. 움직임 설정은 그대로 유지됩니다."
            wrapMode: Text.Wrap
            font.pixelSize: settings.theme.typeScale.caption
        }
    }
    Loader {
        objectName: "widgetSection"
        visible: settings.selectedSection === "widgets"
        active: settings.sectionVisited("widgets")
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
        sourceComponent: WidgetSettings { theme: settings.theme }
    }
    Loader {
        objectName: "islandSection"
        visible: settings.selectedSection === "island"
        active: settings.sectionVisited("island")
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
        sourceComponent: IslandSettings { theme: settings.theme }
    }
    Loader {
        id: presets
        objectName: "presetSection"
        visible: settings.selectedSection === "profiles"
        active: settings.sectionVisited("profiles")
        Layout.fillWidth: true
        Layout.columnSpan: settings.columns
        sourceComponent: PresetSettings { theme: settings.theme }
    }

}
