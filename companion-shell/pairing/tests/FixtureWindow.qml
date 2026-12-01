import QtQuick
import QtQuick.Window

Window {
    id: fixture
    readonly property string role: Qt.application.arguments[Qt.application.arguments.length - 1]
    readonly property var titles: ({
        first: '첫째 창 · "우유"',
        second: '둘째 창 · <크림>',
        third: '세 번째 창',
        minimum: '최소 크기 창',
        bounded: '넓은 칸 전용 창',
        large: '700픽셀 창',
        maximized: '최대화 창',
        fullscreen: '전체 화면 창',
        dialog: '대화 상자'
    })

    title: role === "dialog" ? "대화 상자 부모" : titles[role]
    readonly property int baseMinimum: role === "large" ? 700 : (role === "bounded" ? 480 : 70)
    minimumWidth: role === "minimum" && Screen.width >= Screen.height ? 860 : baseMinimum
    minimumHeight: role === "minimum" && Screen.width < Screen.height ? 860 : baseMinimum
    width: Math.max(minimumWidth, role === "second" ? 330 : 280)
    height: Math.max(minimumHeight, role === "second" ? 205 : (role === "first" ? 142 : 180))
    visibility: role === "maximized" ? Window.Maximized
              : role === "fullscreen" ? Window.FullScreen : Window.Windowed
    color: "#fff1f4"

    Window {
        transientParent: fixture
        flags: Qt.Dialog
        title: fixture.titles.dialog
        width: 200
        height: 100
        visible: fixture.role === "dialog"
    }
}
