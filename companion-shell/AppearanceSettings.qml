pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "motion.js" as Recipes
import "SettingsSchema.js" as SettingsSchema
import "ThemeCatalog.js" as Catalog
import "NotificationPolicy.js" as NotificationPolicy

ColumnLayout {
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
        rememberSection();
    }
    onThemeChanged: refreshOptions()
    Connections {
        target: settings.theme
        ignoreUnknownSignals: true
        function onEditingOptionsChanged() { settings.refreshOptions(); }
    }
    readonly property bool moving: optionsSnapshot.animationsEnabled && !optionsSnapshot.reducedMotion
    property string selectedSection: "appearance"
    readonly property string activeSection: selectedSection === "presets" ? "profiles"
        : selectedSection === "motion" ? "behavior" : selectedSection
    // Keep opened tools alive so drafts and undo survive a tab switch.
    property var visitedSections: ({})
    function sectionVisited(name) {
        return activeSection === name || visitedSections[name] === true;
    }
    function rememberSection() {
        // The initial selection may not emit a change signal during creation.
        // Remember it too, so a tab switch never discards the first page.
        if (visitedSections[activeSection] === true) return;
        const next = Object.assign({}, visitedSections);
        next[activeSection] = true;
        visitedSections = next;
    }
    onActiveSectionChanged: rememberSection()
    readonly property string motionSummary: {
        const base = Recipes.bases.find(item => item.id === optionsSnapshot.motionBase);
        const dessert = Recipes.desserts.find(item => item.id === optionsSnapshot.motionDessert);
        return (base ? base.label : "") + " × " + (dessert ? dessert.label : "");
    }
    signal openMotionSettings()
    spacing: 20
    MotionStyle { id: tabMotion; theme: settings.theme; channel: "controls" }

    component SectionLoader: Loader {
        id: section
        required property string name
        readonly property bool selected: settings.activeSection === name
        active: settings.sectionVisited(name)
        visible: selected || entry.running
        enabled: selected
        z: selected ? 1 : 0
        width: parent ? parent.width : 0
        opacity: entry.fadeAmount
        transformOrigin: Item.Top
        scale: tabMotion.spatial ? entry.poseScale : 1
        transform: Translate { y: tabMotion.spatial ? entry.poseY : 0 }
        MotionTransition {
            id: entry
            style: tabMotion
            shown: section.selected
            animateOnCompleted: false
            entryScale: tabMotion.spatial ? 0.96 : 1
            entryX: 0
            entryY: Math.min(10, tabMotion.travel)
            exitScale: entryScale
            exitX: 0
            exitY: entryY
        }
    }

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
        required property var theme
        readonly property bool needed: theme.settingsQuarantined === true
        // The second tap within a few seconds confirms starting over.
        property bool confirmFresh: false
        visible: needed
        Layout.fillWidth: true
        implicitHeight: needed ? column.implicitHeight + 32 : 0
        radius: theme.radius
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
                text: "지금은 기본 모양입니다. 복구를 확인할 때까지 설정을 저장하지 않습니다."
                color: card.theme.secondary
            }
            RecoveryLine {
                theme: card.theme
                objectName: "settingsRecoveryStatus"
                text: card.theme.rescueProgress || (card.theme.rescueStatus === "available"
                    ? "정상 백업 있음" + (card.theme.lastGoodSavedAt ? " (" + card.theme.lastGoodSavedAt + ")" : "")
                    : card.theme.rescueStatus === "unavailable" ? "사용 가능한 백업을 찾지 못했습니다."
                    : card.theme.rescueStatus === "failed" ? "백업 상태를 확인하지 못했습니다. 다시 확인하세요."
                    : "백업 상태를 확인하세요.")
                Accessible.role: Accessible.StaticText
            }
            TouchButton {
                objectName: "retryRecoveryStatus"
                theme: card.theme
                Layout.fillWidth: true
                visible: !card.theme.lastGoodAvailable || card.theme.rescueBusy
                enabled: !card.theme.rescueBusy
                plain: true
                text: "백업 다시 확인"
                onClicked: {
                    card.confirmFresh = false;
                    confirmTimeout.stop();
                    card.theme.refreshRescueStatus();
                }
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
            TouchButton {
                id: recoveryMore
                property bool open: false
                objectName: "settingsRecoveryDetailsToggle"
                theme: card.theme
                plain: true
                text: open ? "자세히 닫기" : "자세히"
                label: "설정 파일 복구 " + text
                Accessible.description: recoveryDetails.text
                Accessible.checkable: true
                Accessible.checked: open
                onClicked: open = !open
            }
            RecoveryLine {
                id: recoveryDetails
                objectName: "settingsRecoveryDetails"
                theme: card.theme
                visible: recoveryMore.open
                text: (card.needed ? "파일 위치: " + card.theme.settingsPath + "\n" : "")
                      + "메모·할 일·고정한 앱·저장한 꾸밈은 원래 파일에 남아 있습니다. 복구해도 문제가 있던 파일은 따로 보관합니다. 직접 고치려면 셸을 끈 뒤 파일을 고치고 다시 시작하세요."
                color: card.theme.secondary
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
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
        Layout.preferredWidth: 1
        Layout.alignment: Qt.AlignTop
        spacing: 10
    }

    // An unreadable settings file comes first: nothing below can be saved until then.
    Item {
        objectName: "settingsRecovery"
        Layout.fillWidth: true
        readonly property alias item: recovery.item
        visible: recovery.active
        // A Loader retains its last implicit size after unloading the card.
        implicitHeight: item ? item.implicitHeight : 0
        Loader {
            id: recovery
            width: parent.width
            active: settings.theme.settingsQuarantined === true
            sourceComponent: SettingsRecovery { theme: settings.theme }
        }
    }

    Rectangle {
        objectName: "saveStatusChip"
        Layout.alignment: Qt.AlignRight
        visible: settings.theme.savingSettings || settings.theme.saveStatus === "applied" || settings.theme.saveStatus === "failed"
        implicitWidth: statusText.implicitWidth + 20
        implicitHeight: statusText.implicitHeight + 8
        radius: height / 2
        color: settings.theme.tint
        Text {
            id: statusText
            anchors.centerIn: parent
            text: settings.theme.savingSettings ? "저장 중…" : settings.theme.saveStatus === "failed" ? "저장 실패" : "적용됨"
            color: settings.theme.secondary
            font.family: settings.theme.fontFamily
            font.pixelSize: settings.theme.typeScale.caption
            Accessible.role: Accessible.StaticText
        }
    }

    TabBar {
        id: sections
        objectName: "customizationSections"
        readonly property real trackRadius: Math.min(height / 2, settings.theme.radius)
        Layout.fillWidth: true
        Accessible.name: "꾸미기 영역"
        readonly property var options: [["appearance", "테마"], ["widgets", "바탕 화면 카드"],
            ["island", "진행 중인 일"], ["behavior", "화면 동작"], ["profiles", "저장한 꾸밈"]]
        currentIndex: options.findIndex(option => option[0] === settings.activeSection)
        padding: 4
        spacing: 2
        function selectTab(index) {
            const next = (index + count) % count;
            settings.selectedSection = options[next][0];
            itemAt(next).forceActiveFocus(Qt.TabFocusReason);
        }
        background: Rectangle { radius: sections.trackRadius; color: settings.theme.card }
        Repeater {
            model: sections.options
            TabButton {
                id: tab
                required property var modelData
                text: modelData[1]
                focusPolicy: checked || activeFocus ? Qt.StrongFocus : Qt.ClickFocus
                Accessible.name: text
                padding: 4
                implicitHeight: Math.max(48, contentItem.implicitHeight + 8)
                height: sections.availableHeight
                onClicked: settings.selectedSection = modelData[0]
                Keys.onLeftPressed: sections.selectTab(sections.currentIndex + (mirrored ? 1 : -1))
                Keys.onRightPressed: sections.selectTab(sections.currentIndex + (mirrored ? -1 : 1))
                background: Rectangle {
                    radius: Math.max(0, sections.trackRadius - sections.padding)
                    color: tab.checked ? settings.theme.tint : tab.hovered ? settings.theme.hover : "transparent"
                    border.width: tab.visualFocus ? 2 : 0
                    border.color: settings.theme.berry
                }
                contentItem: Text {
                    text: tab.text
                    wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    color: tab.checked ? settings.theme.berry : settings.theme.ink
                    font.family: settings.theme.fontFamily
                    font.pixelSize: settings.theme.typeScale.control
                }
            }
        }
    }

    Item {
        Layout.fillWidth: true
        Layout.preferredHeight: implicitHeight
        clip: true
        readonly property var activePage: [appearancePage, behaviorPage, widgetsPage, islandPage, profilesPage]
            .find(page => page && page.selected)
        implicitHeight: activePage ? activePage.implicitHeight : 0
        SectionLoader {
            id: appearancePage
            objectName: "themeStudioSection"
            name: "appearance"
            sourceComponent: ColumnLayout {
                spacing: 20
                ThemeStudio {
                    theme: settings.theme
                    blurAvailable: settings.blurAvailable
                    Layout.fillWidth: true
                }
                Section {
                    Caption { text: "앱 아이콘"; Accessible.role: Accessible.Heading }
                    Caption { text: "앱 바와 실행 목록의 아이콘만 바꿉니다. 직접 만든 아이콘은 삭제하지 않습니다." }
                    GridLayout {
                        objectName: "appIconModeSelector"
                        Layout.fillWidth: true
                        columns: width >= 500 ? 4 : 2
                        columnSpacing: 6
                        rowSpacing: 6
                        Repeater {
                            model: [{id:"custom",name:"내 꾸밈"}, {id:"original",name:"앱 원본"},
                                    {id:"system",name:"시스템"}, {id:"pack",name:"아이콘 팩"}]
                            TouchButton {
                                required property var modelData
                                readonly property bool selected: settings.optionsSnapshot.appIconMode === modelData.id
                                objectName: "appIconMode_" + modelData.id
                                theme: settings.theme
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                baseHeight: 48
                                text: (selected ? "✓ " : "") + modelData.name
                                label: modelData.name + " 아이콘"
                                accent: selected
                                Accessible.role: Accessible.RadioButton
                                Accessible.checkable: true
                                Accessible.checked: selected
                                onClicked: settings.theme.setOption("appIconMode",modelData.id)
                            }
                        }
                    }
                    Group {
                        theme: settings.theme
                        Layout.fillWidth: true
                        visible: settings.optionsSnapshot.appIconMode !== "custom"
                        enabled: visible
                        ListRow {
                            objectName: "appIconOverlayToggle"
                            theme: settings.theme
                            toggle: true
                            text: "개별 꾸밈 함께 사용"
                            note: "선택한 아이콘 위에 직접 만든 앱 아이콘을 우선 표시"
                            current: settings.optionsSnapshot.appIconOverlay === true
                            divider: false
                            onClicked: settings.theme.toggleOption("appIconOverlay")
                        }
                    }
                    ComboBox {
                        id: packChoice
                        objectName: "appIconPackChoice"
                        Layout.fillWidth: true
                        Layout.minimumHeight: 48
                        visible: settings.optionsSnapshot.appIconMode === "pack"
                        enabled: visible && model.length > 0 && settings.theme.settingsWritable !== false
                        model: settings.theme.iconThemeChoices || []
                        currentIndex: model.indexOf(settings.optionsSnapshot.appIconTheme)
                        displayText: currentIndex >= 0 ? currentText
                            : settings.optionsSnapshot.appIconTheme ? settings.optionsSnapshot.appIconTheme + " · 미확인" : "설치된 팩 선택"
                        Accessible.name: "설치된 앱 아이콘 팩"
                        font.family: settings.theme.fontFamily
                        font.pixelSize: settings.theme.typeScale.control
                        contentItem: Text {
                            leftPadding: 12
                            rightPadding: 32
                            text: packChoice.displayText
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            verticalAlignment: Text.AlignVCenter
                            font: packChoice.font
                            color: settings.theme.ink
                        }
                        background: Rectangle {
                            radius: Catalog.controlRadius(settings.theme)
                            color: settings.theme.card
                            border.width: packChoice.activeFocus ? 2 : 1
                            border.color: packChoice.activeFocus ? settings.theme.berry : settings.theme.stroke
                        }
                        onActivated: index => settings.theme.setOptions({appIconMode:"pack",appIconTheme:model[index]})
                    }
                    Caption {
                        visible: settings.optionsSnapshot.appIconMode === "pack"
                        text: settings.theme.iconPackState === "loading" ? "아이콘 팩 읽는 중…"
                            : settings.theme.iconPackState === "unavailable" ? "이 팩이 설치되어 있지 않습니다. 앱 원본을 표시합니다."
                            : settings.theme.iconPackState === "error" ? "팩을 읽지 못했습니다. 마지막 확인된 팩 또는 원본을 표시합니다."
                            : settings.theme.iconPackState === "ready" ? "팩에 없는 아이콘은 앱 원본으로 표시합니다."
                            : "시스템에 설치한 팩을 선택하세요. 공유 설정은 팩 이름만 포함합니다."
                    }
                    TouchButton {
                        objectName: "refreshAppIconPacks"
                        theme: settings.theme
                        Layout.fillWidth: true
                        visible: settings.optionsSnapshot.appIconMode === "pack"
                        enabled: visible && settings.theme.iconPackState !== "loading"
                        text: "설치된 팩 새로고침"
                        plain: true
                        onClicked: settings.theme.refreshIconThemes()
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
                    Caption { text: "글자 크기" }
                    Segmented {
                        objectName: "textScaleSelector"
                        theme: settings.theme
                        Layout.fillWidth: true
                        label: "글자 크기"
                        options: [[0.9, "작게"], [1.0, "기본"], [1.15, "크게"], [1.3, "더 크게"]]
                        current: settings.optionsSnapshot.textScale
                        onChosen: value => settings.theme.setOption("textScale", value)
                    }
                }
            }
        }

        SectionLoader {
            id: behaviorPage
            objectName: "behaviorSection"
            name: "behavior"
            // Search routes select behavior before requesting control focus.
            // Other tabs need not construct this entire settings grid.
            sourceComponent: GridLayout {
                id: behaviorGrid
                columns: width >= 620 ? 2 : 1
                columnSpacing: 28
                rowSpacing: 20

                Section {
                    Caption { text: "한 손 조작" }
                    Segmented {
                        objectName: "reachHandSelector"
                        theme: settings.theme
                        Layout.fillWidth: true
                        label: "한 손 조작"
                        options: [["off", "기본"], ["left", "왼손"], ["right", "오른손"]]
                        current: settings.optionsSnapshot.reachHand
                        onChosen: value => settings.theme.setOption("reachHand", value)
                    }
                    ToolLabel {
                        theme: settings.theme
                        text: "셸 패널을 손이 닿는 아래쪽으로 배치합니다. 넓이가 충분한 앱 바에서 제어 센터를 열 수 있습니다. 일반 앱은 축소하지 않습니다."
                    }
                    Caption { text: "화면 자판" }
                    Segmented {
                        objectName: "touchKeyboardModeSelector"
                        theme: settings.theme
                        Layout.fillWidth: true
                        label: "화면 자판"
                        Accessible.description: "독립 세션에서 앱에 글자를 입력하는 화면 자판. 자동은 터치 화면이 있을 때 켜집니다"
                        options: [["auto", "자동"], ["on", "항상 켜기"], ["off", "끄기"]]
                        current: settings.optionsSnapshot.touchKeyboardMode
                        onChosen: value => settings.theme.setOption("touchKeyboardMode", value)
                    }
                    Group {
                        theme: settings.theme
                        ListRow {
                            objectName: "touchKeyboardAutoShowToggle"
                            theme: settings.theme
                            toggle: true
                            text: "글 입력란을 누르면 자동으로 띄우기"
                            note: "터치로 누를 때"
                            Accessible.description: "글 입력란을 터치로 누르면 화면 자판을 열고, 입력란을 벗어나면 닫습니다"
                            enabled: settings.optionsSnapshot.touchKeyboardMode !== "off"
                            current: settings.optionsSnapshot.touchKeyboardAutoShow === true
                            divider: false
                            onClicked: settings.theme.toggleOption("touchKeyboardAutoShow")
                        }
                    }
                    ToolLabel {
                        theme: settings.theme
                        text: "독립 세션에서 앱에 글자를 입력하는 화면 자판입니다. 자동은 터치 화면이 있을 때 켜지고, 터치를 쓰는 동안에만 구석에 자판 버튼을 보여 줍니다. 항상 켜기는 마우스로도 쓸 수 있게 버튼을 늘 보여 줍니다."
                    }
                    Caption { text: "화면" }
                    Group {
                        theme: settings.theme
                        border.width: theme.highContrast ? 2 : 0
                        border.color: theme.stroke || theme.berry
                        ListRow {
                            objectName: "highContrastToggle"
                            theme: settings.theme
                            toggle: true
                            text: "고대비 모드"
                            current: settings.optionsSnapshot.highContrast === true
                            onClicked: settings.theme.toggleOption("highContrast")
                        }
                        ListRow {
                            objectName: "reduceTransparencyToggle"
                            theme: settings.theme
                            toggle: true
                            text: "투명도 줄이기"
                            current: settings.optionsSnapshot.reduceTransparency === true
                            onClicked: settings.theme.toggleOption("reduceTransparency")
                        }
                        ListRow {
                            objectName: "touchGesturesToggle"
                            theme: settings.theme
                            toggle: true
                            text: "스와이프 제스처"
                            note: "밀어서 열고 닫기"
                            Accessible.description: "앱 바·패널·알림을 밀어서 열고 닫기"
                            // Read and flip the pending value, so a second tap during a write is not lost.
                            current: settings.optionsSnapshot.touchGesturesEnabled
                            onClicked: settings.theme.toggleOption("touchGesturesEnabled")
                        }
                        ListRow {
                            objectName: "dockAutoHideToggle"
                            theme: settings.theme
                            toggle: true
                            text: "앱 바 자동 숨기기"
                            current: settings.optionsSnapshot.dockAutoHide
                            onClicked: settings.theme.toggleOption("dockAutoHide")
                        }
                        ListRow {
                            id: shellNotificationsRow
                            objectName: "shellNotificationsToggle"
                            theme: settings.theme
                            toggle: true
                            text: "마시멜로 알림 사용"
                            note: settings.notificationState && settings.notificationState.message
                                ? settings.notificationState.message : "시스템 알림 대신"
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
                            title: "둥글기"
                            keyName: "edgeRadius"
                            value: settings.optionsSnapshot.edgeRadius
                            minimum: 0
                            maximum: 48
                            increment: 4
                            divider: false
                            onSettled: amount => settings.theme.setOption("edgeRadius", amount)
                        }
                    }
                    // Saved per-app popup choices, editable even when that app has
                    // nothing in the notification history right now.
                    Caption {
                        id: mutedAppsCaption
                        objectName: "notificationMutedAppsCaption"
                        readonly property var apps: Array.isArray(settings.optionsSnapshot.notificationMutedApps)
                            ? settings.optionsSnapshot.notificationMutedApps : []
                        text: "알림 팝업을 끈 앱" + (apps.length ? " " + apps.length + "/" + NotificationPolicy.mutedAppLimit : "")
                        // Keep keyboard focus in this list when a row leaves it.
                        function unmute(app, index, hadFocus) {
                            const current = mutedAppsCaption.apps;
                            const next = NotificationPolicy.changeMutedApps(current, app, false);
                            if (next === current || !settings.theme.setOption("notificationMutedApps", next)) return false;
                            if (hadFocus) Qt.callLater(() => mutedAppsCaption.restoreFocus(index));
                            return true;
                        }
                        function restoreFocus(index) {
                            const count = mutedAppRows.count;
                            const row = count ? mutedAppRows.itemAt(Math.min(index, count - 1)) : null;
                            (row || shellNotificationsRow).forceActiveFocus(Qt.TabFocusReason);
                        }
                    }
                    Group {
                        objectName: "notificationMutedApps"
                        theme: settings.theme
                        border.width: theme.highContrast ? 2 : 0
                        border.color: theme.stroke || theme.berry
                        Repeater {
                            id: mutedAppRows
                            model: mutedAppsCaption.apps
                            ListRow {
                                id: mutedAppRow
                                required property string modelData
                                required property int index
                                objectName: "notificationMutedApp_" + index
                                theme: settings.theme
                                toggle: true
                                current: false
                                text: mutedAppRow.modelData
                                note: "팝업 꺼짐 · 누르면 다시 켭니다"
                                Accessible.name: mutedAppRow.modelData + " 알림 팝업"
                                divider: mutedAppRow.index < mutedAppRows.count - 1
                                // The delegate owns its app; a changed list replaces it.
                                onClicked: mutedAppsCaption.unmute(mutedAppRow.modelData, mutedAppRow.index, mutedAppRow.activeFocus)
                            }
                        }
                        ToolLabel {
                            objectName: "notificationMutedAppsEmpty"
                            theme: settings.theme
                            visible: mutedAppRows.count === 0
                            Layout.margins: 16
                            text: "팝업을 끈 앱이 없습니다. 알림 센터에서 앱을 고르고 팝업 끄기를 누르면 여기에 표시됩니다."
                        }
                    }
                    ToolLabel {
                        theme: settings.theme
                        text: "마시멜로 알림에 적용되며 다시 시작해도 유지됩니다. 앱이 알려 준 표시 이름 기준이라 같은 이름의 다른 앱에도 적용될 수 있습니다. 중요 알림은 계속 표시하고, 알림 이력은 지우지 않습니다."
                    }
                    // History retention and lock-screen privacy (NotifyCenter).
                    // Private choices, never part of an appearance profile.
                    Caption { text: "알림 보관 기간" }
                    Segmented {
                        objectName: "notificationRetentionSelector"
                        theme: settings.theme
                        Layout.fillWidth: true
                        label: "알림 보관 기간"
                        Accessible.description: "알림 센터에 지난 알림을 남겨 두는 기간"
                        options: [[0, "세션 동안"], [60, "1시간"], [1440, "1일"], [10080, "7일"]]
                        current: NotificationPolicy.retentionMinutes(settings.optionsSnapshot.notificationRetentionMinutes)
                        onChosen: value => settings.theme.setOption("notificationRetentionMinutes", value)
                    }
                    Group {
                        theme: settings.theme
                        border.width: theme.highContrast ? 2 : 0
                        border.color: theme.stroke || theme.berry
                        ListRow {
                            objectName: "notificationLockPrivacyToggle"
                            theme: settings.theme
                            toggle: true
                            text: "잠금 중 알림 내용 숨기기"
                            note: "앱 이름과 ‘새 알림’만 표시"
                            Accessible.description: "화면이 잠겨 있는 동안 알림의 제목·본문·그림·동작 버튼을 숨기고 앱 이름만 표시합니다"
                            current: settings.optionsSnapshot.notificationLockPrivacy !== false
                            divider: false
                            onClicked: settings.theme.toggleOption("notificationLockPrivacy")
                        }
                    }
                    ToolLabel {
                        objectName: "notificationRetentionNote"
                        theme: settings.theme
                        text: "알림 기록은 메모리에만 두고 파일에 저장하지 않아 다시 시작하면 비워집니다. 기간이 지난 알림은 알림 센터를 열 때와 다음 확인 때 지웁니다. 중요 알림, 앱이 유지를 요청한 알림, 화면에 떠 있는 팝업은 남겨 둡니다. 잠금을 풀면 알림 내용이 다시 보입니다."
                    }
                }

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
                        text: "움직임 설정으로 누름 반응 꺼짐"
                        wrapMode: Text.Wrap
                        Accessible.role: Accessible.StaticText
                    }
                    Group {
                        theme: settings.theme
                        border.width: theme.highContrast ? 2 : 0
                        border.color: theme.stroke || theme.berry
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
                            note: "페이드만 사용"
                            Accessible.description: "이동과 반동 없이 페이드만"
                            enabled: settings.optionsSnapshot.animationsEnabled
                            current: settings.optionsSnapshot.reducedMotion
                            onClicked: settings.theme.toggleOption("reducedMotion")
                        }
                        ListRow {
                            objectName: "openMotionSettings"
                            theme: settings.theme
                            text: "움직임 자세히"
                            note: settings.motionSummary
                            divider: false
                            onClicked: settings.openMotionSettings()
                        }
                    }
                }

                Section {
                    Layout.columnSpan: behaviorGrid.columns
                    Caption { text: "그래픽 품질" }
                    Segmented {
                        objectName: "graphicsQuality"
                        theme: settings.theme
                        Layout.fillWidth: true
                        label: "그래픽 품질"
                        options: [["simple", "간소화"], ["balanced", "균형"], ["detail", "정밀"]]
                        Accessible.description: "간소화는 장식과 그림자를 줄여 가볍게 합니다."
                        current: settings.optionsSnapshot.graphicsQuality || "balanced"
                        onChosen: value => settings.theme.setOption("graphicsQuality", value)
                    }
                    Group {
                        theme: settings.theme
                        border.width: theme.highContrast ? 2 : 0
                        border.color: theme.stroke || theme.berry
                        ListRow {
                            objectName: "graphicsOnBatteryToggle"
                            theme: settings.theme
                            toggle: true
                            text: "배터리 사용 시 간소화"
                            note: settings.theme.graphicsOnBattery === true && settings.theme.onBatteryPower === true
                                ? "지금 적용 중" : ""
                            Accessible.description: note || "전원 연결 시 선택한 품질로 복귀"
                            current: settings.optionsSnapshot.graphicsOnBattery === true
                            divider: false
                            onClicked: settings.theme.toggleOption("graphicsOnBattery")
                        }
                    }
                }
            }
        }

        SectionLoader {
            id: widgetsPage
            objectName: "widgetSection"
            name: "widgets"
            sourceComponent: WidgetSettings { theme: settings.theme }
        }
        SectionLoader {
            id: islandPage
            objectName: "islandSection"
            name: "island"
            sourceComponent: IslandSettings { theme: settings.theme }
        }
        SectionLoader {
            id: profilesPage
            objectName: "presetSection"
            name: "profiles"
            sourceComponent: PresetSettings { theme: settings.theme }
        }
    }
}
