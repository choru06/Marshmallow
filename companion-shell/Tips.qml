pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent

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
        ["view-grid", "앱 바(독) 열기와 접기", "화면 아래 가운데 손잡이를 누르면 앱 바가 나옵니다. 제스처를 켰다면 위로 밀어서 열 수도 있어요. 앱 바를 한 번 더 위로 밀면 앱 보관함, 아래로 밀면 자동 숨김 앱 바가 접힙니다. 앱이 많으면 안에서 좌우로 스크롤하세요."],
        ["preferences-system-windows", "연결 상태와 열린 창", "오른쪽 위 시계를 누르면 소리·인터넷을 조절하는 제어 센터가 열립니다. 왼쪽 위 앱 이름을 누르면 열린 창이 나타납니다. 제스처를 켰다면 두 곳을 아래로 밀어 열 수도 있어요."],
        ["go-previous", "화면 닫기와 돌아가기", "닫기는 ×, 이전 화면은 뒤로 버튼을 누르세요. 키보드의 Esc로도 닫습니다. 제스처를 켰다면 제어 센터 아래 손잡이는 위로, 앱 보관함·열린 창 위 손잡이는 아래로 밀어 닫습니다. 조금만 끌고 놓으면 돌아옵니다. 하위 화면 제목을 오른쪽으로 밀면 제어 센터로 돌아갑니다."],
        ["view-grid", "앱 분류 고르기", "앱 보관함 위쪽의 분류 이름을 누릅니다. 제스처를 켰다면 목록을 좌우로 밀어 분류를 바꿀 수도 있어요. 위아래로는 목록을 스크롤합니다. 검색어는 그대로 유지됩니다."],
        ["pin", "자주 쓰는 앱 고정하기", "앱 아이콘을 길게 누르거나 앱 보관함의 ⋯ 버튼을 눌러 앱 바에 고정합니다. 키보드는 메뉴 키 또는 Shift+F10을 쓰세요."],
        ["edit-find", "검색창으로 더 빠르게", "앱 보관함에서는 앱 이름뿐 아니라 \"타이머 10\", \"집중\", \"어둡게\", \"메모\", 계산식도 입력할 수 있어요."],
        ["timer", "진행 중인 일(아일랜드)", "타이머와 재생 중인 곡은 위쪽 가운데에 뜹니다. 누르면 조절 버튼이 펼쳐집니다."],
        ["notifications", "알림 정리하기", "알림 팝업을 옆으로 밀면 이력에 보관합니다. 알림 목록에서 옆으로 밀면 해당 알림을 지웁니다. 읽으려고 누르고 있는 동안은 자동으로 사라지지 않습니다. 제스처를 끈 경우에는 알림의 닫기 버튼을 사용하세요."],
        ["audio-volume-high", "음량과 밝기", "막대의 손잡이를 끌어 조절합니다. 막대를 가볍게 한 번 누르면 값이 갑자기 바뀌지 않습니다."],
        ["columns", "두 창 나란히", "열린 창에서 두 창을 차례로 고르면 놓일 자리가 먼저 보입니다. 이 기능을 지원하는 환경에서 사용할 수 있어요."],
        ["configure", "달력 보기", "제어 센터의 시각 아래 날짜를 누르면 달력이 펼쳐집니다."],
        ["configure", "편한 움직임 고르기", "모양과 움직임에서 스와이프 제스처를 끄거나 움직임을 줄일 수 있습니다. 닫기·뒤로 버튼과 키보드는 계속 사용할 수 있습니다."]
    ]
    implicitHeight: Math.min(560, column.implicitHeight)

    function openDestination(destination) {
        if (canNavigate) stateModel.openPage(destination);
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
            RowLayout {
                Layout.fillWidth: true
                spacing: 14
                Mascot { theme: page.theme; mood: "happy" }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Text {
                        Layout.fillWidth: true
                        text: "하나씩 눌러 시작해 보세요."
                        wrapMode: Text.Wrap
                        color: page.theme.ink
                        font.family: page.theme.fontFamily
                        font.variableAxes: page.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: page.theme.typeScale.body
                        Accessible.role: Accessible.Heading
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "오른쪽 위 시계 → 쓰는 법에서 언제든 다시 볼 수 있어요."
                        wrapMode: Text.Wrap
                        color: page.theme.secondary
                        font.family: page.theme.fontFamily
                        font.variableAxes: page.theme.fontAxes(Font.Normal)
                        font.pixelSize: page.theme.typeScale.caption + 1
                    }
                }
            }
            GridLayout {
                objectName: "beginnerGuideActions"
                Layout.fillWidth: true
                columns: width >= 360 ? 2 : 1
                columnSpacing: 12
                rowSpacing: 16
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
                            function activateFromKey(event) {
                                event.accepted = true;
                                if (!event.isAutoRepeat && enabled) click();
                            }
                            Keys.onReturnPressed: event => activateFromKey(event)
                            Keys.onEnterPressed: event => activateFromKey(event)
                            onClicked: page.openDestination(step.modelData.id)
                        }
                        Text {
                            Layout.fillWidth: true
                            Layout.leftMargin: 4
                            Layout.rightMargin: 4
                            text: step.modelData.note
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            color: page.theme.secondary
                            font.family: page.theme.fontFamily
                            font.variableAxes: page.theme.fontAxes(Font.Normal)
                            font.pixelSize: page.theme.typeScale.caption
                        }
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                Layout.leftMargin: 4
                Layout.topMargin: 4
                text: "조금 더 익숙해지면"
                color: page.theme.ink
                wrapMode: Text.Wrap
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: page.theme.typeScale.control
                Accessible.role: Accessible.Heading
            }
            Group {
                theme: page.theme
                Repeater {
                    model: page.tips
                    Item {
                        id: tip
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        implicitHeight: tipRow.implicitHeight + 24
                        Rectangle {
                            visible: tip.index < page.tips.length - 1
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
                                    color: page.theme.ink
                                    font.family: page.theme.fontFamily
                                    font.variableAxes: page.theme.fontAxes(Font.Bold)
                                    font.weight: Font.Bold
                                    font.pixelSize: page.theme.typeScale.control
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: tip.modelData[2]
                                    wrapMode: Text.Wrap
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
        }
    }
}
