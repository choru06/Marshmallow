pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent

// The gestures that are not written on the screen, in one place.
Item {
    id: page
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property var tips: [
        ["view-grid", "독 부르기와 접기", "화면 아래 가운데 손잡이를 누르거나 위로 민 뒤 놓습니다. 독을 위로 밀면 앱 보관함, 아래로 밀면 자동 숨김 독이 접힙니다. 앱이 많으면 독 안에서 좌우로 스크롤하세요."],
        ["preferences-system-windows", "위에서 끌어 열기", "오른쪽 위 상태 칩을 아래로 밀면 제어 센터, 왼쪽 위 앱 이름을 아래로 밀면 열린 창이 나타납니다. 칩을 눌러도 됩니다."],
        ["go-previous", "패널 닫기와 돌아가기", "제어 센터 아래 손잡이는 위로, 앱 보관함·열린 창 위 손잡이는 아래로 밀어 닫습니다. 조금만 끌고 놓으면 돌아옵니다. 하위 화면 제목을 오른쪽으로 밀면 제어 센터로 돌아갑니다."],
        ["view-grid", "앱 분류 넘기기", "앱 목록을 좌우로 밀어 이전·다음 분류를 고릅니다. 위아래로는 목록을 스크롤합니다. 검색 중에도 검색어가 유지됩니다."],
        ["pin", "앱 메뉴 열기", "앱 아이콘을 길게 누르거나 앱 보관함의 ⋯ 버튼을 눌러 앱을 열거나 독에 고정합니다. 키보드는 메뉴 키 또는 Shift+F10을 쓰세요."],
        ["edit-find", "검색창으로 시키기", "앱 보관함 검색창에 \"타이머 10\", \"집중\", \"어둡게\", \"메모\", 또는 계산식을 씁니다."],
        ["timer", "아일랜드", "타이머와 재생 중인 곡은 위쪽 가운데에 뜹니다. 누르면 펼쳐집니다."],
        ["notifications", "알림 치우기", "알림 팝업을 옆으로 밀면 이력에 보관합니다. 알림 목록에서 옆으로 밀면 해당 알림을 지웁니다. 읽으려고 누르고 있는 동안은 자동으로 사라지지 않습니다."],
        ["audio-volume-high", "음량과 밝기", "막대는 누른 자리가 아니라 끈 거리만큼 움직입니다."],
        ["columns", "두 창 나란히", "열린 창에서 두 창을 차례로 고르면 놓일 자리가 먼저 보입니다."],
        ["configure", "날짜를 누르면 달력", "제어 센터의 시각 아래 날짜를 누릅니다."],
        ["configure", "편한 움직임 고르기", "모양과 움직임에서 스와이프 제스처를 끄거나 움직임을 줄일 수 있습니다. 닫기·뒤로 버튼과 키보드는 계속 사용할 수 있습니다."]
    ]
    implicitHeight: Math.min(560, column.implicitHeight)

    Flickable {
        anchors.fill: parent
        contentWidth: width
        contentHeight: column.implicitHeight
        clip: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}
        ColumnLayout {
            id: column
            width: parent.width
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                spacing: 16
                Mascot { theme: page.theme; mood: "happy" }
                Text {
                    Layout.fillWidth: true
                    text: "화면에 적혀 있지 않은 동작들이에요."
                    wrapMode: Text.Wrap
                    color: page.theme.secondary
                    font.family: page.theme.fontFamily
                    font.variableAxes: page.theme.fontAxes(Font.Normal)
                    font.pixelSize: page.theme.typeScale.control
                }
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
