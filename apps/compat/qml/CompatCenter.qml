import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 호환성 앱 센터")
    width: 880
    height: 720
    minimumWidth: 360
    readonly property var overviewData: host.overview
    onClosing: function(close) {
        if (host.busy) close.accepted = false
        else host.cancelProposal()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("호환성 앱 센터")
                Layout.fillWidth: true
            }
            MallowButton {
                objectName: "refreshButton"
                theme: root.theme
                text: qsTr("새로고침")
                enabled: !root.host.busy
                onClicked: root.host.refresh()
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: qsTr("등록된 프로그램을 확인하고 실행하세요. 명령 발견은 호환성을 보장하지 않습니다.")
        }
        TabBar {
            id: tabs
            Layout.fillWidth: true
            enabled: !root.host.busy && !root.host.proposal.token
            TabButton { text: qsTr("내 앱"); font.pixelSize: root.theme.body }
            TabButton { text: qsTr("엔진"); font.pixelSize: root.theme.body }
            TabButton { text: qsTr("등록"); font.pixelSize: root.theme.body }
        }
        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: tabs.currentIndex
            ColumnLayout {
                spacing: 8
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("등록 %1개 · 손상된 등록 %2개").arg(root.overviewData.apps.length).arg(root.overviewData.invalid_count)
                }
                ListView {
                    id: appList
                    objectName: "appList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 8
                    model: root.overviewData.apps
                    reuseItems: true
                    ScrollBar.vertical: ScrollBar {}
                    delegate: Item {
                        id: appRow
                        required property var modelData
                        width: ListView.view.width
                        height: Math.max(root.theme.target + 20, 76)
                        MallowCard {
                            anchors.fill: parent
                            theme: root.theme
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    MallowLabel {
                                        theme: root.theme
                                        Layout.fillWidth: true
                                        maximumLineCount: 1
                                        elide: Text.ElideRight
                                        heading: true
                                        text: appRow.modelData.name
                                    }
                                    MallowLabel {
                                        theme: root.theme
                                        Layout.fillWidth: true
                                        text: appRow.modelData.engine
                                    }
                                }
                                MallowButton {
                                    theme: root.theme
                                    text: qsTr("실행 확인")
                                    enabled: !root.host.busy && !root.host.proposal.token
                                    onClicked: root.host.prepareApp(appRow.modelData.id)
                                }
                            }
                        }
                    }
                }
                MallowLabel {
                    theme: root.theme
                    visible: root.overviewData.apps.length === 0
                    Layout.fillWidth: true
                    text: qsTr("새로고침하여 등록된 앱을 확인하거나 등록 탭에서 추가하세요.")
                }
            }
            ScrollView {
                id: engineScroll
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: engineScroll.availableWidth
                    spacing: 8
                    MallowLabel {
                        theme: root.theme
                        heading: true
                        text: qsTr("런타임 명령 상태")
                        Layout.fillWidth: true
                    }
                    Repeater {
                        model: root.overviewData.engines
                        delegate: MallowLabel {
                            required property var modelData
                            theme: root.theme
                            Layout.fillWidth: true
                            text: modelData.engine + " — " + (
                                modelData.status === "command-found" ? qsTr("명령 발견") :
                                modelData.status === "file-required" ? qsTr("실행 파일 필요") : qsTr("명령 없음"))
                        }
                    }
                    MallowLabel {
                        theme: root.theme
                        heading: true
                        text: qsTr("관리 Wine 환경")
                        Layout.fillWidth: true
                    }
                    MallowLabel {
                        theme: root.theme
                        text: qsTr("환경 %1개 · 미확인 %2개").arg(root.overviewData.prefixes.length).arg(root.overviewData.prefix_invalid_count)
                        Layout.fillWidth: true
                    }
                    // Virtualized list avoids constructing thousands of delegates.
                    ListView {
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.min(300, root.overviewData.prefixes.length * 44)
                        clip: true
                        model: root.overviewData.prefixes
                        ScrollBar.vertical: ScrollBar {}
                        delegate: MallowLabel {
                            required property var modelData
                            theme: root.theme
                            width: ListView.view.width
                            height: 44
                            maximumLineCount: 1
                            elide: Text.ElideRight
                            text: modelData.name + " — " + modelData.state
                        }
                    }
                }
            }
            ScrollView {
                id: registrationScroll
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: registrationScroll.availableWidth
                    spacing: 8
                    MallowLabel {
                        theme: root.theme
                        heading: true
                        text: qsTr("새 앱 등록")
                        Layout.fillWidth: true
                    }
                    MallowLabel { theme: root.theme; text: qsTr("앱 이름") }
                    MallowField {
                        id: appName
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 120
                        Accessible.name: qsTr("앱 이름")
                    }
                    MallowLabel { theme: root.theme; text: qsTr("실행 엔진") }
                    ComboBox {
                        id: selectedEngine
                        Layout.fillWidth: true
                        Layout.minimumHeight: root.theme.target
                        model: root.host.registrationEngines
                        Accessible.name: qsTr("실행 엔진")
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("실행 파일의 절대 경로 또는 설치 앱 ID")
                    }
                    MallowField {
                        id: targetPath
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 4096
                        Accessible.name: qsTr("실행 대상")
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("Wine prefix 경로 (Wine 실행 시 필요)")
                    }
                    MallowField {
                        id: prefixPath
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 4096
                        Accessible.name: qsTr("Wine prefix")
                    }
                    MallowButton {
                        theme: root.theme
                        primary: true
                        text: qsTr("앱 등록")
                        enabled: !root.host.busy && appName.text.trim().length > 0 && targetPath.text.length > 0
                        onClicked: root.host.registerApp(appName.text, selectedEngine.currentText, targetPath.text, prefixPath.text)
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("신뢰하는 앱만 등록하세요. 설치 파일은 지원하지 않으며 EXE도 설치 프로그램일 수 있습니다.")
                    }
                }
            }
        }
        // Inline review panel; no default approval or automatic execution.
        MallowCard {
            id: review
            theme: root.theme
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? reviewLayout.implicitHeight + 24 : 0
            visible: !!root.host.proposal.token
            ColumnLayout {
                id: reviewLayout
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 12
                MallowLabel {
                    theme: root.theme
                    heading: true
                    text: qsTr("실행 계획 확인")
                    Layout.fillWidth: true
                }
                ScrollView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 112
                    contentWidth: availableWidth
                    clip: true
                    TextArea {
                        readOnly: true
                        textFormat: TextEdit.PlainText
                        wrapMode: TextEdit.WrapAnywhere
                        color: root.theme.ink
                        text: root.host.proposal.plan ? JSON.stringify(root.host.proposal.plan, null, 2) : ""
                        Accessible.name: qsTr("실행 계획")
                    }
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("신뢰한 프로그램인지 확인하세요. 실행은 샌드박스가 아닙니다.")
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowButton {
                        theme: root.theme
                        text: qsTr("취소")
                        onClicked: root.host.cancelProposal()
                    }
                    Item { Layout.fillWidth: true }
                    MallowButton {
                        objectName: "confirmLaunch"
                        theme: root.theme
                        primary: true
                        text: qsTr("실행")
                        enabled: !root.host.busy && !!root.host.proposal.token
                        onClicked: root.host.confirmApp(root.host.proposal.token)
                    }
                }
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.status
            Accessible.name: text
        }
    }
}
