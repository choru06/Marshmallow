pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland

// The card on the desktop layer, under every window: the time, the date and the marshmallow.
PanelWindow {
    id: today
    required property var shell
    readonly property int pad: 22
    screen: shell.targetScreen
    visible: shell.theme.desktopWidget === true
    anchors.top: true
    anchors.left: true
    margins.top: 72
    margins.left: 24
    implicitWidth: todayCard.width + 2 * pad
    implicitHeight: todayCard.height + 2 * pad
    color: "transparent"
    // Decoration only: every touch goes to the desktop underneath.
    mask: Region {}
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.namespace: "marshmallow-today"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    WlrLayershell.layer: WlrLayer.Bottom
    Rectangle {
        id: todayCard
        x: today.pad
        y: today.pad
        width: todayRow.implicitWidth + 44
        height: todayRow.implicitHeight + 36
        radius: 28
        color: shell.panelColor
        SurfaceShadow { dark: shell.theme.isDark; cornerRadius: todayCard.radius }
        RowLayout {
            id: todayRow
            anchors.centerIn: parent
            spacing: 20
            Mascot {
                theme: shell.theme
                mood: shell.mood
                Layout.alignment: Qt.AlignBottom
                Layout.bottomMargin: 6
            }
            ColumnLayout {
                spacing: 4
                Text {
                    text: Qt.formatTime(shell.clock.date, "HH:mm")
                    color: shell.theme.ink
                    font.family: shell.theme.fontFamily
                    font.variableAxes: shell.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: 52
                    lineHeight: 0.9
                }
                Text {
                    text: Qt.locale("ko_KR").toString(shell.clock.date, "M월 d일 dddd")
                    color: shell.theme.ink
                    font.family: shell.theme.fontFamily
                    font.variableAxes: shell.theme.fontAxes(Font.Normal)
                    font.pixelSize: shell.theme.typeScale.body
                }
                Text {
                    visible: text !== ""
                    Layout.maximumWidth: 240
                    text: shell.theme.memo.trim().split("\n")[0]
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: shell.theme.berry
                    font.family: shell.theme.fontFamily
                    font.variableAxes: shell.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: shell.theme.typeScale.control
                }
                Text {
                    text: shell.shellTimer.running ? (shell.shellTimer.focus ? "집중 중 · " : "타이머 ") + Math.floor(shell.shellTimer.remaining / 60) + ":" + String(shell.shellTimer.remaining % 60).padStart(2, "0")
                        : shell.quiet ? "방해 금지 중이에요"
                        : shell.noteCount > 0 ? "새 알림 " + shell.noteCount + "개"
                        : shell.greeting
                    color: shell.theme.secondary
                    font.family: shell.theme.fontFamily
                    font.variableAxes: shell.theme.fontAxes(Font.Normal)
                    font.pixelSize: shell.theme.typeScale.caption + 1
                }
            }
        }
    }
}
