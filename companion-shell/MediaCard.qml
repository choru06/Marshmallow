import QtQuick
import QtQuick.Layouts
import Quickshell.Services.Mpris

// What is playing, with the three transport buttons. Loaded on its own so a session
// without MPRIS still gets the rest of the control center.
Rectangle {
    id: card
    required property var theme
    readonly property var player: {
        const list = Mpris.players.values;
        return list.find(p => p.isPlaying) || list.find(p => p.trackTitle) || null;
    }
    readonly property bool present: player !== null
    implicitHeight: 76
    radius: 20
    color: theme.card

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 16
        anchors.rightMargin: 8
        spacing: 4
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 3
            Text {
                Layout.fillWidth: true
                text: card.player ? (card.player.trackTitle || card.player.identity || "재생 중") : ""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                font.family: card.theme.fontFamily
                font.variableAxes: card.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: card.theme.typeScale.control
                color: card.theme.ink
            }
            Text {
                Layout.fillWidth: true
                text: card.player ? (card.player.trackArtist || card.player.identity || "") : ""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                font.family: card.theme.fontFamily
                font.variableAxes: card.theme.fontAxes(Font.Normal)
                font.pixelSize: card.theme.typeScale.caption
                color: card.theme.secondary
            }
        }
        TouchButton {
            theme: card.theme
            Layout.preferredWidth: 48
            curve: 24
            plain: true
            symbol: "skip-back"
            label: "이전 곡"
            enabled: !!card.player && card.player.canGoPrevious
            onClicked: card.player.previous()
        }
        TouchButton {
            theme: card.theme
            Layout.preferredWidth: 48
            curve: 24
            strong: true
            symbol: card.player && card.player.isPlaying ? "pause" : "play"
            label: card.player && card.player.isPlaying ? "일시 정지" : "재생"
            enabled: !!card.player && card.player.canTogglePlaying
            onClicked: card.player.togglePlaying()
        }
        TouchButton {
            theme: card.theme
            Layout.preferredWidth: 48
            curve: 24
            plain: true
            symbol: "skip-next"
            label: "다음 곡"
            enabled: !!card.player && card.player.canGoNext
            onClicked: card.player.next()
        }
    }
}
