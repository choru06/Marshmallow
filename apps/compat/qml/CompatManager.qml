import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 호환성 관리자")
    width: 740
    height: 760
    minimumWidth: 360
    readonly property var approval: host.approval
    property string selectedId: ""
    property string selectedPrefix: ""
    readonly property bool prefixApproval: approval.kind === "bind" || approval.kind === "init"
    readonly property bool selectedEmpty: {
        const rows = host.prefixes
        for (let i = 0; i < rows.length; ++i) {
            if (rows[i].name === selectedPrefix && rows[i].state === "empty") return true
        }
        return false
    }
    property int page: 0
    onPageChanged: host.clearRecipe()

    Component.onCompleted: {
        host.setActive(active && visible)
        host.refresh()
    }
    onActiveChanged: host.setActive(active && visible && visibility !== Window.Minimized)
    onVisibilityChanged: host.setActive(active && visible && visibility !== Window.Minimized)
    onClosing: event => { event.accepted = host.requestClose() }

    Connections {
        target: root.host
        function onRegistered() {
            appName.clear()
            target.clear()
            prefixPath.clear()
            root.page = 0
        }
        function onPrefixCreated() { newPrefix.clear() }
        function onPrefixBound() { engineBin.clear() }
        function onChanged() {
            if (!root.selectedEmpty && root.selectedPrefix) root.selectedPrefix = ""
            if (!root.approval.token && launchDialog.visible)
                launchDialog.close()
        }
    }

    MallowConfirmDialog {
        id: launchDialog
        objectName: "compatLaunchDialog"
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(440, parent.width - 24)
        title: root.prefixApproval ? qsTr("Wine 환경 작업 승인") : qsTr("등록 앱 실행 승인")
        message: (root.approval.name || "") + "\n"
                 + (root.prefixApproval ? qsTr("미리보기의 환경 및 엔진을 확인하세요. 연결은 되돌릴 수 없으며 초기화는 Wine을 실행합니다. 신뢰하는 엔진만 사용하세요.")
                    : qsTr("미리보기에서 확인한 실행 계획을 사용합니다. 신뢰하는 프로그램만 실행하세요. 실행 환경은 보안 샌드박스가 아닙니다."))
        confirmationText: root.prefixApproval ? qsTr("작업 승인") : qsTr("실행")
        onAccepted: {
            if (root.active && root.visible && root.approval.token) {
                if (root.prefixApproval) root.host.approvePrefix(root.approval.token)
                else root.host.approveLaunch(root.approval.token)
            } else root.host.cancelApproval()
        }
        onRejected: root.host.cancelApproval()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 10
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("호환성 관리자")
                Layout.fillWidth: true
            }
            MallowButton {
                theme: root.theme
                text: qsTr("새로고침")
                enabled: !root.host.busy
                onClicked: root.host.refresh()
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.status
            Accessible.name: text
        }
        GridLayout {
            Layout.fillWidth: true
            columns: width >= Math.max(680, root.theme.body * 42) ? 5 : 2
            Repeater {
                model: [qsTr("등록 앱"), qsTr("앱 등록"), qsTr("Wine 환경"), qsTr("엔진 상태"), qsTr("앱 호환 설정")]
                MallowButton {
                    required property int index
                    required property string modelData
                    theme: root.theme
                    text: modelData
                    primary: root.page === index
                    Layout.fillWidth: true
                    enabled: !root.host.busy
                    onClicked: {
                        root.host.cancelApproval()
                        root.page = index
                    }
                }
            }
        }
        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.page

            ColumnLayout {
                spacing: 8
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("등록된 프로그램을 선택해 실행 계획을 먼저 확인하세요.")
                }
                ListView {
                    id: appsList
                    objectName: "compatAppsList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 6
                    model: root.host.apps
                    reuseItems: true
                    ScrollBar.vertical: ScrollBar {}
                    delegate: MallowButton {
                        required property var modelData
                        theme: root.theme
                        width: appsList.width - 12
                        text: modelData.display_name + " · " + modelData.engine
                        primary: root.selectedId === modelData.id
                        Accessible.name: text
                        enabled: !root.host.busy
                        onClicked: {
                            root.selectedId = modelData.id
                            root.host.prepareLaunch(modelData.id)
                        }
                    }
                    MallowLabel {
                        anchors.centerIn: parent
                        width: Math.max(0, parent.width - 32)
                        theme: root.theme
                        visible: appsList.count === 0
                        text: qsTr("등록된 앱이 없습니다. 앱 등록 탭을 사용하세요.")
                        horizontalAlignment: Text.AlignHCenter
                    }
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: !!root.approval.token && !root.prefixApproval
                    heading: true
                    text: qsTr("실행 계획 — 아직 실행되지 않았습니다.")
                }
                ScrollView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 190
                    visible: !!root.approval.token && !root.prefixApproval
                    clip: true
                    TextArea {
                        text: root.approval.plan || ""
                        readOnly: true
                        textFormat: TextEdit.PlainText
                        wrapMode: TextEdit.WrapAnywhere
                        color: root.theme.ink
                        selectByMouse: true
                        Accessible.name: qsTr("실행 계획 원문")
                    }
                }
                RowLayout {
                    visible: !!root.approval.token && !root.prefixApproval
                    Layout.fillWidth: true
                    MallowButton {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("취소")
                        onClicked: root.host.cancelApproval()
                    }
                    MallowButton {
                        theme: root.theme
                        Layout.fillWidth: true
                        primary: true
                        text: qsTr("계획 확인 및 실행")
                        enabled: !root.host.busy && !!root.approval.token
                        onClicked: launchDialog.open()
                    }
                }
            }

            ScrollView {
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: parent.width
                    spacing: 8
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        heading: true
                        text: qsTr("이미 설치된 앱 등록")
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("등록은 실행이나 설치를 수행하지 않습니다. 파일 앱은 절대 경로를 입력하세요.")
                    }
                    MallowField {
                        id: appName
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 120
                        placeholderText: qsTr("앱 이름")
                        Accessible.name: placeholderText
                    }
                    ComboBox {
                        id: engineChoice
                        Layout.fillWidth: true
                        model: ["wine", "android", "flatpak", "flatpak-user", "flatpak-system", "snap", "steam", "appimage"]
                        Accessible.name: qsTr("실행 엔진")
                    }
                    MallowField {
                        id: target
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 4096
                        placeholderText: qsTr("실행 파일 경로 또는 앱 ID")
                        Accessible.name: placeholderText
                    }
                    MallowField {
                        id: prefixPath
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: engineChoice.currentText === "wine"
                        maximumLength: 4096
                        placeholderText: qsTr("기존 Wine prefix 절대 경로")
                        Accessible.name: placeholderText
                    }
                    MallowButton {
                        theme: root.theme
                        Layout.fillWidth: true
                        primary: true
                        text: qsTr("앱 등록 (실행하지 않음)")
                        enabled: !root.host.busy && appName.text.trim().length > 0 && target.text.trim().length > 0
                                 && !appName.inputMethodComposing && !target.inputMethodComposing
                                 && (!prefixPath.visible || (prefixPath.text.length > 0 && !prefixPath.inputMethodComposing))
                        onClicked: root.host.registerApp(appName.text, engineChoice.currentText,
                            target.text, prefixPath.visible ? prefixPath.text : "")
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("등록 후 목록을 갱신합니다. Wine 환경은 Wine 환경 탭에서 생성·연결·초기화할 수 있습니다.")
                    }
                }
            }

            ColumnLayout {
                spacing: 6
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("빈 환경을 만들고 선택하세요. 기존 환경은 덮어쓰지 않습니다.")
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowField {
                        id: newPrefix
                        objectName: "compatNewPrefix"
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 64
                        placeholderText: qsTr("새 환경 이름 (영문/숫자)")
                        Accessible.name: placeholderText
                    }
                    MallowButton {
                        theme: root.theme
                        text: qsTr("생성")
                        enabled: !root.host.busy && !newPrefix.inputMethodComposing
                                 && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(newPrefix.text)
                        onClicked: root.host.createPrefix(newPrefix.text)
                    }
                }
                ListView {
                    id: prefixList
                    objectName: "compatPrefixList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 6
                    model: root.host.prefixes
                    reuseItems: true
                    ScrollBar.vertical: ScrollBar {}
                    delegate: MallowButton {
                        required property var modelData
                        theme: root.theme
                        width: prefixList.width - 12
                        primary: root.selectedPrefix === modelData.name
                        enabled: !root.host.busy && modelData.state === "empty"
                        text: modelData.name + " · " + (modelData.state === "layout-present" ? qsTr("구조 확인")
                               : modelData.state === "empty" ? qsTr("비어 있음") : qsTr("미확인/부분 초기화"))
                        onClicked: {
                            root.host.cancelApproval()
                            root.selectedPrefix = modelData.name
                        }
                    }
                    MallowLabel {
                        anchors.centerIn: parent
                        theme: root.theme
                        visible: prefixList.count === 0
                        text: qsTr("관리 Wine 환경이 없습니다.")
                    }
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: root.selectedPrefix ? qsTr("선택: ") + root.selectedPrefix : qsTr("빈 환경을 선택하세요.")
                }
                MallowField {
                    id: engineBin
                    theme: root.theme
                    Layout.fillWidth: true
                    maximumLength: 4096
                    placeholderText: qsTr("설치된 Wine bin 절대 경로 (선택)")
                    Accessible.name: placeholderText
                    onTextEdited: root.host.cancelApproval()
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("경로를 입력했다면 먼저 연결 계획을 승인하세요. 기존 연결 또는 시스템 Wine으로 초기화하려면 경로 입력을 비우세요.")
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= 480 ? 2 : 1
                    MallowButton {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("엔진 연결 계획")
                        enabled: !root.host.busy && root.selectedEmpty && engineBin.text.startsWith("/")
                                 && !engineBin.inputMethodComposing
                        onClicked: root.host.preparePrefix(root.selectedPrefix, "bind", engineBin.text)
                    }
                    MallowButton {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("초기화 계획")
                        enabled: !root.host.busy && root.selectedEmpty && engineBin.text.length === 0
                                 && !engineBin.inputMethodComposing
                        onClicked: root.host.preparePrefix(root.selectedPrefix, "init", "")
                    }
                }
                ScrollView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 150
                    visible: root.prefixApproval
                    clip: true
                    TextArea {
                        text: root.prefixApproval ? root.approval.plan : ""
                        readOnly: true
                        textFormat: TextEdit.PlainText
                        wrapMode: TextEdit.WrapAnywhere
                        color: root.theme.ink
                        selectByMouse: true
                        Accessible.name: qsTr("Wine 환경 작업 계획 원문")
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: root.prefixApproval
                    MallowButton {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("취소")
                        onClicked: root.host.cancelApproval()
                    }
                    MallowButton {
                        theme: root.theme
                        Layout.fillWidth: true
                        primary: true
                        text: qsTr("계획 확인 및 승인")
                        enabled: !root.host.busy && root.prefixApproval
                        onClicked: launchDialog.open()
                    }
                }
            }

            ColumnLayout {
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("PATH 명령 발견 여부입니다. 설치 완료, 버전 또는 실제 호환성은 확인하지 않습니다.")
                }
                ListView {
                    id: engineList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: root.host.engines
                    reuseItems: true
                    ScrollBar.vertical: ScrollBar {}
                    delegate: MallowLabel {
                        required property var modelData
                        theme: root.theme
                        width: engineList.width - 12
                        padding: 8
                        text: modelData.name + " · " + (modelData.status === "command-found" ? qsTr("명령 발견")
                            : modelData.status === "file-required" ? qsTr("파일 필요") : qsTr("명령 미확인"))
                            + (!modelData.implemented ? " · " + qsTr("어댑터 미구현") : "")
                    }
                }
            }

            RecipeEditor {
                host: root.host
                theme: root.theme
                Layout.fillWidth: true
                Layout.fillHeight: true
            }
        }
    }
}
