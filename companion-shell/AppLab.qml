// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell

// The lab works on user-owned overrides; its state owns all helper operations.
ColumnLayout {
    id: page
    required property var theme
    required property var lab
    readonly property var selected: lab.selectedApp || null
    readonly property string editorKey: selected ? selected.id : ""
    onEditorKeyChanged: if (editorPose && editorPose.initialized) {
        if (editorKey) editorPose.replayContinuous();
        else editorPose.settle();
    }
    MotionStyle { id: editorMotion; theme: page.theme; channel: "controls" }
    MotionTransition {
        id: editorPose
        objectName: "appLabEditorTransition"
        visible: false
        style: editorMotion
        animateOnCompleted: false
        entryX: 0
        entryY: editorMotion.spatial ? Math.min(8, editorMotion.travel) : 0
        entryScale: editorMotion.spatial ? 0.96 : 1
    }
    Component.onCompleted: {
        if (page.lab && page.lab.preloadApps === false
                && typeof page.lab.ensureInitialList === "function")
            page.lab.ensureInitialList();
    }
    property bool customizedOnly: false
    readonly property int customizedCount: (lab.apps || []).filter(isCustomized).length
    readonly property var matches: matchingApps(lab.apps || [], search.text, customizedOnly)
    function isCustomized(app) {
        return !!app && (!!app.profile || !!app.iconOverride);
    }
    function matchingApps(apps, query, onlyCustomized) {
        const normalize = value => String(value).normalize("NFKC").toLowerCase();
        const terms = normalize(query).trim().split(/\s+/).filter(Boolean);
        return apps.filter(app => (!onlyCustomized || isCustomized(app))
            && terms.every(term => normalize([app.name, app.id, app.genericName || ""].join(" ")).includes(term)));
    }
    spacing: 16

    component Caption: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: page.theme.secondary
        font.family: page.theme.fontFamily
        font.pixelSize: page.theme.typeScale.caption + 1
    }
    // Caveats stay folded; assistive technology still gets them from the button.
    component Details: InlineDetails { theme: page.theme }

    component Heading: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: page.theme.ink
        font.family: page.theme.fontFamily
        font.variableAxes: page.theme.fontAxes(Font.Bold)
        font.weight: Font.Bold
        font.pixelSize: page.theme.typeScale.body + 1
        Accessible.role: Accessible.Heading
    }
    component Status: Text {
        required property var operations
        Layout.fillWidth: true
        visible: operations.includes(page.lab.lastOperation) && text !== ""
        text: page.lab.busy ? page.lab.busyMessage : page.lab.message
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: page.lab.isError ? page.theme.berry : page.theme.secondary
        font.family: page.theme.fontFamily
        font.pixelSize: page.theme.typeScale.control
        Accessible.role: page.lab.isError ? Accessible.AlertMessage : Accessible.StaticText
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        TextField {
            id: search
            objectName: "appLabSearch"
            Layout.fillWidth: true
            implicitHeight: 52
            placeholderText: "꾸밀 앱 검색"
            Accessible.name: "꾸밀 앱 검색"
            selectByMouse: true
            leftPadding: 14
            rightPadding: 14
            font.family: page.theme.fontFamily
            font.pixelSize: page.theme.typeScale.control
            color: page.theme.ink
            placeholderTextColor: page.theme.secondary
            selectionColor: page.theme.berry
            selectedTextColor: page.theme.paper
            onTextChanged: appList.currentIndex = 0
            onAccepted: if (page.matches.length && !page.lab.busy) page.lab.selectApp(page.matches[0].id)
            Keys.onDownPressed: appList.focusRow(appList.currentIndex)
            background: Rectangle {
                radius: page.theme.radius
                color: page.theme.card
                border.width: search.activeFocus ? 2 : 0
                border.color: page.theme.berry
            }
        }
        TouchButton {
            objectName: "appLabRefresh"
            theme: page.theme
            Layout.preferredWidth: 52
            baseHeight: 52
            symbol: "restart"
            label: "설치한 앱 목록 새로 고침"
            enabled: !page.lab.busy
            onClicked: page.lab.refresh()
        }
    }
    TouchButton {
        objectName: "appLabCustomizedOnly"
        theme: page.theme
        Layout.fillWidth: true
        text: (page.customizedOnly ? "✓ 꾸민 앱만" : "꾸민 앱만 보기") + " (" + page.customizedCount + ")"
        accent: page.customizedOnly
        Accessible.role: Accessible.CheckBox
        Accessible.checkable: true
        Accessible.checked: page.customizedOnly
        onClicked: {
            page.customizedOnly = !page.customizedOnly;
            appList.currentIndex = page.matches.length ? 0 : -1;
            if (page.matches.length) appList.positionViewAtIndex(0, ListView.Beginning);
        }
    }
    Rectangle {
        Layout.fillWidth: true
        objectName: "appLabListFrame"
        // Before an app is chosen the list is the whole task; give it room.
        implicitHeight: page.matches.length ? Math.min(page.selected ? 4 : 8, page.matches.length) * 64 + 8 : 76
        radius: page.theme.radius
        color: page.theme.card
        ListView {
            id: appList
            objectName: "appLabList"
            anchors.fill: parent
            anchors.margins: 4
            clip: true
            model: page.matches
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            function focusRow(index) {
                if (!count) return;
                currentIndex = Math.max(0, Math.min(count - 1, index));
                positionViewAtIndex(currentIndex, ListView.Contain);
                Qt.callLater(() => {
                    const item = itemAtIndex(currentIndex);
                    if (item) item.forceActiveFocus(Qt.TabFocusReason);
                });
            }
            delegate: Button {
                id: appRow
                required property var modelData
                required property int index
                objectName: "appLabApp_" + modelData.id
                width: appList.width
                height: 64
                leftPadding: 12
                rightPadding: 12
                enabled: !page.lab.busy
                focusPolicy: Qt.StrongFocus
                activeFocusOnTab: index === appList.currentIndex
                Accessible.name: modelData.name
                Accessible.description: [modelData.id, modelData.iconOverride ? "아이콘 적용됨" : "",
                    modelData.profile ? "외형 설정 저장됨" : ""].filter(Boolean).join(", ")
                Accessible.role: Accessible.RadioButton
                Accessible.checkable: true
                Accessible.checked: page.lab.selectedId === modelData.id
                onClicked: page.lab.selectApp(modelData.id)
                onActiveFocusChanged: if (activeFocus) {
                    appList.currentIndex = index;
                    appList.positionViewAtIndex(index, ListView.Contain);
                }
                Keys.onDownPressed: appList.focusRow(index + 1)
                Keys.onReturnPressed: event => {
                    if (!event.isAutoRepeat) page.lab.selectApp(modelData.id);
                }
                Keys.onEnterPressed: event => {
                    if (!event.isAutoRepeat) page.lab.selectApp(modelData.id);
                }
                Keys.onUpPressed: {
                    if (index === 0) search.forceActiveFocus(Qt.TabFocusReason);
                    else appList.focusRow(index - 1);
                }
                background: PressSurface {
                    theme: page.theme
                    baseColor: page.lab.selectedId === appRow.modelData.id ? page.theme.tint : "transparent"
                    selected: page.lab.selectedId === appRow.modelData.id
                    keyboardFocus: appRow.visualFocus
                    pressed: appRow.down
                    hovered: appRow.hovered
                    curve: Math.min(page.theme.radius, 20)
                }
                contentItem: RowLayout {
                    spacing: 12
                    // Every row keeps its icon slot so names line up: the app's
                    // original icon, else its theme icon, else a generic one.
                    Item {
                        objectName: "appLabAppIcon"
                        Layout.preferredWidth: 40
                        Layout.preferredHeight: 40
                        Image {
                            id: appIcon
                            anchors.fill: parent
                            source: appRow.modelData.icon
                                || (appRow.modelData.iconName ? Quickshell.iconPath(appRow.modelData.iconName, true) : "")
                            sourceSize: Qt.size(64, 64)
                            fillMode: Image.PreserveAspectFit
                            visible: source.toString() !== "" && status !== Image.Error
                        }
                        ShellGlyph {
                            objectName: "appLabAppIconFallback"
                            anchors.centerIn: parent
                            width: 28
                            height: 28
                            theme: page.theme
                            tone: page.theme.secondary
                            monochrome: true
                            visible: !appIcon.visible
                            source: Qt.resolvedUrl("icons/apps.svg")
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 4
                        Text {
                            Layout.fillWidth: true
                            text: appRow.modelData.name
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            color: page.theme.ink
                            font.family: page.theme.fontFamily
                            font.pixelSize: page.theme.typeScale.control
                        }
                        Text {
                            Layout.fillWidth: true
                            // The desktop id is noise for people; show what kind of app it is.
                            visible: text !== ""
                            text: [appRow.modelData.genericName !== appRow.modelData.name ? appRow.modelData.genericName || "" : "",
                                appRow.modelData.iconOverride ? "아이콘 적용" : "",
                                appRow.modelData.profile ? "외형 저장" : ""].filter(Boolean).join(" · ")
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            color: page.theme.secondary
                            font.family: page.theme.fontFamily
                            font.pixelSize: page.theme.typeScale.caption
                        }
                    }
                }
            }
        }
        Text {
            anchors.centerIn: parent
            width: parent.width - 24
            visible: page.matches.length === 0
            objectName: "appLabEmpty"
            text: page.lab.busy ? "앱 목록을 읽고 있습니다…" : search.text.trim() ? "검색한 앱이 없습니다."
                : page.customizedOnly ? "아직 꾸민 앱이 없습니다. 전체 앱에서 선택하세요."
                : "표시할 앱이 없습니다. 목록을 새로 고쳐 주세요."
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            color: page.theme.secondary
            font.family: page.theme.fontFamily
            font.pixelSize: page.theme.typeScale.control
        }
    }
    Caption {
        visible: !page.selected
        text: "앱을 선택하세요"
    }
    Details {
        visible: !page.selected
        name: "appLabIntroDetails"
        about: "앱 꾸미기"
        body: "앱을 고르면 아이콘과 외형을 바꿀 수 있습니다. 원래 파일은 그대로 두며 언제든 되돌릴 수 있습니다."
    }
    Status { objectName: "appLabMessage"; operations: ["", "list", "detail"] }
    ColumnLayout {
        objectName: "appLabEditor"
        visible: page.selected !== null
        Layout.fillWidth: true
        spacing: 16
        opacity: editorPose.fadeAmount
        transformOrigin: Item.Top
        scale: editorMotion.spatial ? editorPose.poseScale : 1
        transform: Translate { y: editorMotion.spatial ? editorPose.poseY : 0 }
        Heading { text: page.selected ? page.selected.name : ""; font.pixelSize: page.theme.typeScale.body + 5 }
        Caption {
            objectName: "appLabSelectedOutsideFilter"
            visible: page.customizedOnly && !!page.selected && !page.matches.some(app => app.id === page.selected.id)
            text: "선택한 앱은 현재 목록에 없지만 편집 내용은 유지됩니다."
        }
        GridLayout {
            Layout.fillWidth: true
            columns: width >= 620 ? 2 : 1
            columnSpacing: 24
            rowSpacing: 24
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.alignment: Qt.AlignTop
                spacing: 12
                Heading { text: "아이콘" }
                TouchButton {
                    objectName: "appLabPreview"
                    theme: page.theme
                    Layout.fillWidth: true
                    text: page.lab.previews.length ? "다시 만들기" : "아이콘 만들기"
                    enabled: !!page.selected && !page.lab.busy && page.lab.profileColorsValid
                    onClicked: page.lab.previewIcons()
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: 3
                    columnSpacing: 8
                    rowSpacing: 8
                    Repeater {
                        model: page.lab.previews
                        Button {
                            id: preview
                            required property var modelData
                            objectName: "appLabIcon_" + modelData.style
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            implicitHeight: 144
                            padding: 8
                            enabled: !page.lab.busy && modelData.available
                            focusPolicy: Qt.StrongFocus
                            Accessible.name: modelData.label + " 아이콘"
                            Accessible.description: modelData.reason || ""
                            Accessible.role: Accessible.RadioButton
                            Accessible.checkable: true
                            Accessible.checked: page.lab.iconStyle === modelData.style
                            onClicked: page.lab.iconStyle = modelData.style
                            background: Rectangle {
                                color: preview.down || preview.visualFocus ? page.theme.pressed : page.theme.card
                                radius: Math.min(page.theme.radius, 24)
                                border.width: page.lab.iconStyle === preview.modelData.style || preview.visualFocus ? 2 : 0
                                border.color: page.theme.berry
                            }
                            contentItem: ColumnLayout {
                                spacing: 8
                                Image {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 88
                                    source: preview.modelData.url || ""
                                    visible: preview.modelData.available
                                    sourceSize: Qt.size(128, 128)
                                    fillMode: Image.PreserveAspectFit
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: preview.modelData.label
                                    textFormat: Text.PlainText
                                    horizontalAlignment: Text.AlignHCenter
                                    elide: Text.ElideRight
                                    color: page.theme.ink
                                    font.family: page.theme.fontFamily
                                    font.pixelSize: page.theme.typeScale.caption + 1
                                }
                                Text {
                                    Layout.fillWidth: true
                                    visible: !preview.modelData.available
                                    text: "지원 안 됨"
                                    textFormat: Text.PlainText
                                    horizontalAlignment: Text.AlignHCenter
                                    elide: Text.ElideRight
                                    color: page.theme.secondary
                                    font.family: page.theme.fontFamily
                                    font.pixelSize: page.theme.typeScale.caption
                                }
                            }
                        }
                    }
                }
                Details {
                    readonly property var blocked: (page.lab.previews || []).filter(item => !item.available)
                    visible: blocked.length > 0
                    name: "appLabIconDetails"
                    about: "만들 수 없는 아이콘"
                    body: blocked.map(item => item.label + ": " + (item.reason || "이 앱에서는 만들 수 없습니다.")).join("\n")
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    TouchButton {
                        objectName: "appLabApplyIcon"
                        theme: page.theme
                        text: "적용"
                        label: "선택한 아이콘 적용"
                        strong: true
                        enabled: !page.lab.busy && page.lab.canApplyIcon
                        onClicked: page.lab.applyIcon(page.lab.iconStyle)
                    }
                    TouchButton {
                        objectName: "appLabResetIcon"
                        theme: page.theme
                        text: "원래 아이콘으로"
                        enabled: !page.lab.busy && page.lab.hasIconOverride
                        onClicked: page.lab.resetIcon()
                    }
                }
                Caption {
                    objectName: "appLabIconState"
                    text: page.lab.hasIconOverride ? "만든 아이콘 사용 중" : "원래 아이콘"
                }
                Caption {
                    objectName: "appLabStalePreview"
                    visible: page.lab.previewsStale
                    text: "변경됨 · 다시 만든 뒤 적용"
                    color: page.theme.berry
                }
                Status { objectName: "appLabIconMessage"; operations: ["preview-icons", "apply-icon", "reset-icon"] }
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.alignment: Qt.AlignTop
                spacing: 12
                Heading { text: "색·실행" }
                Caption {
                    visible: !!page.lab.detail && !page.lab.profileSupported
                    text: "앱 테마 미지원"
                }
                Details {
                    visible: page.lab.profileHint !== ""
                    name: "appLabCompatibility"
                    about: "앱 호환성"
                    body: page.lab.profileHint
                }
                Segmented {
                    objectName: "appLabEngine"
                    theme: page.theme
                    Layout.fillWidth: true
                    label: "앱 테마 방식"
                    options: page.lab.profileEngines
                    current: page.lab.profileDraft.engine
                    enabled: !page.lab.busy && page.lab.profileSupported
                    onChosen: value => page.lab.changeProfile("engine", value)
                }
                Segmented {
                    objectName: "appLabFlavour"
                    theme: page.theme
                    Layout.fillWidth: true
                    label: "앱 색상"
                    options: page.theme.flavours.map(name => [name, page.theme.lightPalettes[name].name])
                    current: page.lab.profileDraft.flavour
                    enabled: !page.lab.busy && !!page.lab.detail
                    onChosen: value => page.lab.changeProfile("flavour", value)
                }
                Segmented {
                    objectName: "appLabBrightness"
                    theme: page.theme
                    Layout.fillWidth: true
                    label: "앱 밝기"
                    options: [["follow", "셸에 맞춤"], ["light", "밝게"], ["dark", "어둡게"]]
                    current: page.lab.profileDraft.appearance
                    enabled: !page.lab.busy && !!page.lab.detail
                    onChosen: value => page.lab.changeProfile("appearance", value)
                }
                TextField {
                    id: profileAccent
                    objectName: "appLabAccent"
                    Layout.fillWidth: true
                    implicitHeight: 52
                    enabled: !page.lab.busy && !!page.lab.detail
                    text: page.lab.profileDraft.accent
                    placeholderText: "강조색 #RRGGBB (선택)"
                    Accessible.name: "앱과 아이콘 강조색, 비우면 기본색"
                    maximumLength: 32
                    selectByMouse: true
                    leftPadding: 14
                    rightPadding: 14
                    color: page.theme.ink
                    placeholderTextColor: page.theme.secondary
                    selectionColor: page.theme.berry
                    selectedTextColor: page.theme.paper
                    font.family: page.theme.fontFamily
                    font.pixelSize: page.theme.typeScale.control
                    onTextEdited: page.lab.changeProfile("accent", text)
                    background: Rectangle {
                        radius: page.theme.radius
                        color: page.theme.card
                        border.width: profileAccent.activeFocus ? 2 : 0
                        border.color: page.theme.berry
                    }
                }
                Caption {
                    visible: !page.lab.profileColorsValid
                    text: "예: #336699 · 비우면 기본색"
                    color: page.theme.berry
                    Accessible.role: Accessible.AlertMessage
                }
                Group {
                    theme: page.theme
                    enabled: !page.lab.busy && !!page.lab.detail
                    AdjustRow {
                        theme: page.theme
                        title: "모서리"
                        keyName: "appLabRadius"
                        minimum: 8
                        maximum: 40
                        increment: 2
                        value: page.lab.profileDraft.radius
                        divider: false
                        onSettled: value => page.lab.changeProfile("radius", value)
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    TouchButton {
                        objectName: "appLabSaveProfile"
                        theme: page.theme
                        text: "저장"
                        label: "이 앱의 외형 저장. 다음에 열 때 적용됩니다."
                        strong: true
                        enabled: !page.lab.busy && page.lab.profileSupported && page.lab.profileDirty
                        onClicked: page.lab.saveProfile()
                    }
                    TouchButton {
                        objectName: "appLabLaunchProfile"
                        theme: page.theme
                        text: "이 설정으로 실행"
                        enabled: !page.lab.busy && page.lab.profileValid
                        onClicked: page.lab.launchProfile()
                    }
                    TouchButton {
                        objectName: "appLabResetProfile"
                        theme: page.theme
                        text: "기본 실행으로"
                        enabled: !page.lab.busy && page.lab.hasProfile
                        onClicked: page.lab.resetProfile()
                    }
                }
                Caption {
                    objectName: "appLabProfileState"
                    text: page.lab.hasProfile ? "저장됨 · 다음 실행부터" : "기본 실행"
                }
                Status { objectName: "appLabProfileMessage"; operations: ["save-profile", "reset-profile", "launch"] }
            }
        }
    }
}
