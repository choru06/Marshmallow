import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 작업 관리자")
    width: 600
    height: 680
    Component.onCompleted: host.refreshProcesses()
    onClosing: host.closeMonitor()

    function stateName(code) {
        switch (code) {
        case "R": return qsTr("실행 중")
        case "S": return qsTr("대기")
        case "D": return qsTr("입출력 대기")
        case "Z": return qsTr("종료 대기")
        case "T": case "t": return qsTr("정지")
        case "I": return qsTr("유휴")
        default: return qsTr("기타")
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8

        MallowLabel {
            theme: root.theme
            heading: true
            text: qsTr("작업 관리자")
            Layout.fillWidth: true
        }
        MallowLabel {
            theme: root.theme
            text: qsTr("내 계정의 프로세스 · 실제 메모리(RSS) 순")
            Layout.fillWidth: true
        }
        MallowField {
            id: search
            objectName: "processSearch"
            theme: root.theme
            Layout.fillWidth: true
            maximumLength: 128
            placeholderText: qsTr("프로세스 이름 또는 PID")
            Accessible.name: qsTr("프로세스 검색")
            onTextChanged: if (!inputMethodComposing) root.host.searchProcesses(text)
            onInputMethodComposingChanged: if (!inputMethodComposing) root.host.searchProcesses(text)
            Keys.onEscapePressed: clear()
        }
        MallowButton {
            objectName: "refreshProcesses"
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.busy ? qsTr("조회 중…") : qsTr("새로 고침")
            enabled: !root.host.busy
            onClicked: root.host.refreshProcesses()
        }
        MallowLabel {
            objectName: "processStatus"
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.busy ? qsTr("프로세스를 조회하고 있습니다.") : root.host.status
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            visible: !root.host.busy && processes.count === 0
            text: search.text.length > 0 ? qsTr("검색 결과가 없습니다.") : qsTr("표시할 프로세스가 없습니다.")
        }
        ListView {
            id: processes
            objectName: "processList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 4
            model: root.host.rows
            activeFocusOnTab: true
            Accessible.name: qsTr("프로세스 목록")
            ScrollBar.vertical: ScrollBar {}
            delegate: ItemDelegate {
                id: item
                required property var modelData
                required property int index
                width: ListView.view.width
                implicitHeight: Math.max(64, details.implicitHeight + 16)
                highlighted: ListView.isCurrentItem && processes.activeFocus
                Accessible.name: modelData.name + ", PID " + modelData.pid + ", " + root.stateName(modelData.state)
                    + ", " + (modelData.rssBytes / 1048576).toFixed(1) + " MiB"
                background: MallowCard {
                    theme: root.theme
                    color: item.highlighted ? root.theme.tint : root.theme.card
                }
                contentItem: ColumnLayout {
                    id: details
                    spacing: 3
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: item.modelData.name || qsTr("이름 없음")
                        elide: Text.ElideRight
                        wrapMode: Text.NoWrap
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: "PID " + item.modelData.pid + " · " + root.stateName(item.modelData.state)
                            + " · " + (item.modelData.rssBytes / 1048576).toFixed(1) + " MiB"
                    }
                }
                onClicked: {
                    processes.currentIndex = index
                    processes.forceActiveFocus()
                }
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: qsTr("읽기 전용 · 공유 메모리는 중복 계산될 수 있습니다.")
        }
    }
}
