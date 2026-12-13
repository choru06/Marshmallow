pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent
import "TipSearch.js" as TipSearch

// Start with visible actions. The gestures remain an optional second layer.
Item {
    id: page
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property bool canNavigate: typeof stateModel.openPage === "function"
    readonly property var firstSteps: [
        {id: "apps", title: "앱 열기", note: "앱 이름을 입력하거나 목록에서 골라요.", symbol: "view-grid"},
        {id: "appearance", title: "모양 바꾸기", note: "테마를 고르고 지금 모습으로 돌아올 수 있어요.", symbol: "preferences-desktop-color"},
        {id: "controls", title: "소리·인터넷 조절", note: "연결 상태와 음량, 화면 밝기를 확인해요.", symbol: "configure"},
        {id: "windows", title: "열린 창 보기", note: "사용 중인 앱으로 돌아가요.", symbol: "preferences-system-windows"}
    ]
    readonly property var tips: [
        ["view-grid", "앱 바", "아래 가운데 손잡이를 누르면 열립니다. 한 번 더 위로 밀면 앱 보관함입니다."],
        ["preferences-system-windows", "제어 센터와 열린 창", "오른쪽 위 시계는 제어 센터, 왼쪽 위 앱 이름은 열린 창입니다."],
        ["go-previous", "닫기와 뒤로", "×나 뒤로 버튼, 또는 Esc. 제스처를 켰다면 손잡이를 밀어 닫습니다."],
        ["view-grid", "앱 분류", "앱 보관함 목록을 좌우로 밀면 분류가 바뀝니다."],
        ["pin", "앱 고정", "앱을 길게 누르거나 ⋯를 눌러 앱 바에 고정합니다."],
        ["edit-find", "검색창", "앱 이름을 입력하세요. \"타이머 10\", \"메모\", \"어둡게\", 계산식도 됩니다."],
        ["timer", "진행 중인 일", "타이머와 재생 중인 곡이 위쪽 가운데에 뜹니다. 누르면 펼쳐집니다."],
        ["notifications", "알림", "팝업을 옆으로 밀면 보관하고, 목록에서 밀면 지웁니다."],
        ["columns", "두 창 나란히", "열린 창에서 두 창을 차례로 고릅니다."],
        ["configure", "달력", "제어 센터에서 시각 아래 날짜를 누릅니다."],
        ["configure", "제스처와 움직임", "모양과 움직임에서 제스처를 끄거나 움직임을 줄일 수 있습니다."],
        ["notifications", "키보드로 알림 지우기", "Tab으로 알림 카드를 고른 뒤 Delete 키를 누르면 닫기 버튼을 누른 것과 같습니다."],
        ["preferences-desktop-color", "테마 찾기", "모양 바꾸기의 테마 목록에서 이름이나 재질, 장식으로 검색할 수 있습니다."]
    ].concat(stateModel.standaloneMode !== false ? [
        // The launcher offers this entry only in the standalone session.
        ["edit-find", "최근 파일", "검색창에 \"최근 파일\"을 입력하고 고르면 최근에 연 파일을 이름으로 찾아 열 수 있습니다."]
    ] : [])
    readonly property string tipQuery: tipSearch.text
    readonly property bool searchingTips: tipQuery.trim() !== ""
    readonly property var shownTips: TipSearch.filter(tips, tipQuery)
    readonly property string tipResultText: !searchingTips ? ""
        : shownTips.length ? "도움말 " + shownTips.length + "개를 찾았습니다."
        : "찾는 도움말이 없습니다. 다른 낱말로 찾아 보세요."
    function profileKey(action, fallback) {
        const map = stateModel.profileKeymap;
        return stateModel.profileShortcuts === true && map && map[action] ? map[action] : fallback;
    }
    // Keyboard shortcuts, one line each: what to press, then what opens.
    readonly property var shortcuts: [
        {keys: stateModel.profileShortcuts === true ? [profileKey("apps", "Super+A")] : ["Super"], label: "앱 보관함"},
        {keys: ["Alt+Tab", "Super+Tab"], label: "창 전환", plasmaKeys: ["Alt+Tab"]},
        {keys: [profileKey("controls", "Super+C")], label: "제어 센터"},
        {keys: [profileKey("notifications", "Super+N")], label: "알림"},
        {keys: [profileKey("island", "Super+I")], label: "진행 중인 일"},
        {keys: ["Super+Shift+S"], label: "화면 캡처"},
        {keys: [profileKey("lock", "Super+L")], label: "화면 잠금", plasmaKeys: ["Super+L"]}
    ].concat(stateModel.profileShortcuts === true ? [
        {keys: [profileKey("windows", "Super+W")], label: "열린 창"},
        {keys: [profileKey("dock", "Super+D")], label: "앱 바"},
        {keys: [profileKey("files", "Super+E")], label: "파일 관리자"},
        {keys: [profileKey("clipboard", "Super+V")], label: "클립보드 기록"}
    ] : [])
    // The standalone session binds every key above itself. Under Plasma only
    // the ones KWin already provides are certain to work, so only those show.
    readonly property var shownShortcuts: stateModel.standaloneMode !== false ? shortcuts
        : shortcuts.filter(item => item.plasmaKeys).map(item => ({keys: item.plasmaKeys, label: item.label}))
    implicitHeight: Math.min(560, column.implicitHeight)

    // The guide counts as seen only once the user acts on it: one of its
    // destinations, or "다 봤어요". Merely opening the page does not.
    function markSeen() {
        if (theme && theme.tipsSeen !== true && typeof theme.setOption === "function")
            theme.setOption("tipsSeen", true);
    }
    function openDestination(destination) {
        if (!canNavigate) return;
        markSeen();
        stateModel.openPage(destination);
    }
    function finishGuide() {
        markSeen();
        if (typeof stateModel.closeSheet === "function") stateModel.closeSheet();
    }

    function clearTipSearch() {
        tipSearch.forceActiveFocus(Qt.TabFocusReason);
        tipSearch.clear();
    }

    function keepFocusVisible() {
        const window = page.Window.window;
        const focused = window ? window.activeFocusItem : null;
        if (!focused) return;
        let ancestor = focused.parent;
        while (ancestor && ancestor !== column) ancestor = ancestor.parent;
        if (!ancestor) return;
        const position = focused.mapToItem(column, 0, 0);
        const maximum = Math.max(0, scroller.contentHeight - scroller.height);
        if (position.y < scroller.contentY)
            scroller.contentY = Math.max(0, position.y - 8);
        else if (position.y + focused.height > scroller.contentY + scroller.height)
            scroller.contentY = Math.min(maximum, position.y + focused.height - scroller.height + 8);
    }

    Flickable {
        id: scroller
        objectName: "beginnerGuideScroll"
        anchors.fill: parent
        contentWidth: width
        contentHeight: column.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}
        Connections {
            target: page.Window.window
            function onActiveFocusItemChanged() { page.keepFocusVisible(); }
        }
        ColumnLayout {
            id: column
            width: scroller.width
            spacing: 16
            GridLayout {
                objectName: "beginnerGuideActions"
                Layout.fillWidth: true
                columns: width >= 360 ? 2 : 1
                columnSpacing: 12
                rowSpacing: 12
                Repeater {
                    model: page.firstSteps
                    ColumnLayout {
                        id: step
                        required property var modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.alignment: Qt.AlignTop
                        spacing: 6
                        TouchButton {
                            objectName: "guideOpen_" + step.modelData.id
                            theme: page.theme
                            Layout.fillWidth: true
                            text: step.modelData.title
                            label: step.modelData.title
                            Accessible.description: step.modelData.note
                            symbol: step.modelData.symbol
                            accent: true
                            enabled: page.canNavigate
                            onClicked: page.openDestination(step.modelData.id)
                        }
                    }
                }
            }
            // Only there when the standalone daemon has something to say about Korean input.
            HangulInputNotice {
                theme: page.theme
                wanted: page.visible && page.stateModel.standaloneMode !== false
            }
            Text {
                Layout.fillWidth: true
                Layout.leftMargin: 4
                Layout.topMargin: 4
                text: "알아 두면 편한 것"
                color: page.theme.ink
                wrapMode: Text.Wrap
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: page.theme.typeScale.control
                Accessible.role: Accessible.Heading
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                ToolField {
                    id: tipSearch
                    objectName: "guideTipSearch"
                    theme: page.theme
                    label: "도움말 검색"
                    placeholderText: "도움말 검색"
                    maximumLength: 120
                    Accessible.description: page.searchingTips ? page.tipResultText
                        : "여러 낱말을 띄어 쓰면 모두 들어 있는 도움말만 보여 줍니다."
                    Keys.onPressed: event => {
                        if (event.key === Qt.Key_Escape && !inputMethodComposing && text.length) {
                            clear();
                            event.accepted = true;
                        }
                    }
                }
                TouchButton {
                    objectName: "guideTipSearchClear"
                    theme: page.theme
                    Layout.preferredWidth: 48
                    baseHeight: 48
                    text: "×"
                    label: "도움말 검색어 지우기"
                    visible: tipSearch.text.length > 0
                    onClicked: page.clearTipSearch()
                }
            }
            ToolLabel {
                objectName: "guideTipResult"
                theme: page.theme
                Layout.leftMargin: 4
                visible: page.searchingTips
                text: page.tipResultText
                Accessible.role: Accessible.AlertMessage
                Accessible.name: text
            }
            TouchButton {
                objectName: "guideTipEmptyClear"
                theme: page.theme
                Layout.fillWidth: true
                visible: page.searchingTips && page.shownTips.length === 0
                text: "검색 지우기"
                label: "도움말 검색 지우기"
                onClicked: page.clearTipSearch()
            }
            Group {
                objectName: "guideTips"
                theme: page.theme
                visible: page.shownTips.length > 0
                Repeater {
                    model: page.shownTips
                    Item {
                        id: tip
                        required property var modelData
                        required property int index
                        objectName: "guideTip_" + index
                        Layout.fillWidth: true
                        implicitHeight: tipRow.implicitHeight + 24
                        Accessible.role: Accessible.StaticText
                        Accessible.name: modelData[1] + ". " + modelData[2]
                        Rectangle {
                            visible: tip.index < page.shownTips.length - 1
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.leftMargin: 16
                            anchors.rightMargin: 16
                            height: 1
                            color: page.theme.tint
                        }
                        RowLayout {
                            id: tipRow
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: 16
                            anchors.rightMargin: 16
                            spacing: 14
                            ShellGlyph {
                                theme: page.theme
                                tone: page.theme.berry
                                source: Fluent.urlFor(tip.modelData[0])
                                Layout.alignment: Qt.AlignTop
                                Layout.topMargin: 2
                                Layout.preferredWidth: 22
                                Layout.preferredHeight: 22
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3
                                Text {
                                    Layout.fillWidth: true
                                    text: tip.modelData[1]
                                    wrapMode: Text.Wrap
                                    Accessible.ignored: true
                                    color: page.theme.ink
                                    font.family: page.theme.fontFamily
                                    font.variableAxes: page.theme.fontAxes(Font.Bold)
                                    font.weight: Font.Bold
                                    font.pixelSize: page.theme.typeScale.control
                                }
                                Text {
                                    objectName: "guideTipBody"
                                    Layout.fillWidth: true
                                    text: tip.modelData[2]
                                    wrapMode: Text.Wrap
                                    Accessible.ignored: true
                                    color: page.theme.ink
                                    font.family: page.theme.fontFamily
                                    font.variableAxes: page.theme.fontAxes(Font.Normal)
                                    font.pixelSize: page.theme.typeScale.caption + 1
                                }
                            }
                        }
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                Layout.leftMargin: 4
                Layout.topMargin: 4
                text: "자주 쓰는 단축키"
                color: page.theme.ink
                wrapMode: Text.Wrap
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: page.theme.typeScale.control
                Accessible.role: Accessible.Heading
            }
            Group {
                objectName: "beginnerGuideShortcuts"
                theme: page.theme
                Repeater {
                    model: page.shownShortcuts
                    Item {
                        id: shortcut
                        required property var modelData
                        required property int index
                        objectName: "guideShortcut_" + index
                        Layout.fillWidth: true
                        implicitHeight: Math.max(44, shortcutRow.implicitHeight + 16)
                        Accessible.role: Accessible.StaticText
                        Accessible.name: modelData.label + ": " + modelData.keys.join(", ")
                        Rectangle {
                            visible: shortcut.index < page.shownShortcuts.length - 1
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.leftMargin: 16
                            anchors.rightMargin: 16
                            height: 1
                            color: page.theme.tint
                        }
                        RowLayout {
                            id: shortcutRow
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: 16
                            anchors.rightMargin: 16
                            spacing: 12
                            Text {
                                Layout.fillWidth: true
                                text: shortcut.modelData.label
                                elide: Text.ElideRight
                                color: page.theme.ink
                                font.family: page.theme.fontFamily
                                font.variableAxes: page.theme.fontAxes(Font.Normal)
                                font.pixelSize: page.theme.typeScale.control
                                Accessible.ignored: true
                            }
                            Row {
                                objectName: "guideShortcutKeys"
                                spacing: 6
                                Repeater {
                                    model: shortcut.modelData.keys
                                    Rectangle {
                                        id: keyCap
                                        required property string modelData
                                        width: keyText.implicitWidth + 16
                                        height: keyText.implicitHeight + 8
                                        radius: 8
                                        color: page.theme.tint
                                        Accessible.ignored: true
                                        Text {
                                            id: keyText
                                            anchors.centerIn: parent
                                            text: keyCap.modelData
                                            color: page.theme.ink
                                            font.family: page.theme.fontFamily
                                            font.variableAxes: page.theme.fontAxes(Font.Bold)
                                            font.weight: Font.Bold
                                            font.pixelSize: page.theme.typeScale.caption
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            TouchButton {
                objectName: "guideDone"
                theme: page.theme
                Layout.fillWidth: true
                Layout.bottomMargin: 4
                text: "다 봤어요"
                label: "다 봤어요, 쓰는 법 닫기"
                Accessible.description: "처음 쓰는 법을 다 읽었다고 표시하고 닫습니다."
                onClicked: page.finishGuide()
            }
        }
    }
}
