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
        ["view-grid", "독 부르기", "화면 아래 가운데에 손을 대거나 위로 밉니다. 독을 한 번 더 위로 밀면 앱 보관함이 열립니다."],
        ["pin", "독에 고정하기", "앱 보관함이나 독에서 앱 아이콘을 길게 누릅니다."],
        ["edit-find", "검색창으로 시키기", "앱 보관함 검색창에 \"타이머 10\", \"집중\", \"어둡게\", \"메모\", 또는 계산식을 씁니다."],
        ["timer", "아일랜드", "타이머와 일시 정지한 음악도 위쪽 가운데에 뜹니다. 눌러 펼치고 핀으로 고정하세요. Escape나 닫기로 접습니다."],
        ["configure", "나만의 위젯", "모양과 움직임의 위젯 탭에서 종류·순서·위치·크기를 고릅니다. 프리셋 탭에서 모양을 저장하거나 옮길 수 있습니다."],
        ["notifications", "알림 치우기", "알림 팝업은 옆으로 밀면 물러나고, 알림 화면에 남습니다."],
        ["audio-volume-high", "음량과 밝기", "막대는 누른 자리가 아니라 끈 거리만큼 움직입니다."],
        ["columns", "두 창 나란히", "열린 창에서 두 창을 차례로 고르면 놓일 자리가 먼저 보입니다."],
        ["configure", "날짜를 누르면 달력", "제어 센터의 시각 아래 날짜를 누릅니다."]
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
