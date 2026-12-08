import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 앱 센터")
    width: 680
    height: 720
    readonly property bool hasPlan: !!host.plan.engine
    readonly property var audit: host.auditInfo || ({})
    readonly property var auditRows: {
        const rows = {}
        for (const row of (audit.apps || []))
            rows[row.id] = row.status
        return rows
    }
    Component.onCompleted: host.refresh()
    onClosing: host.closeCenter()

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            heading: true
            text: qsTr("내 호환 앱")
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: qsTr("Windows · Android · Linux · 기타 실행 환경")
        }
        MallowField {
            id: search
            objectName: "compatSearch"
            theme: root.theme
            Layout.fillWidth: true
            placeholderText: qsTr("앱 이름 또는 엔진 검색")
            Accessible.name: placeholderText
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                objectName: "compatAdd"
                theme: root.theme
                Layout.fillWidth: true
                enabled: !root.host.busy && !root.hasPlan
                text: qsTr("앱 등록")
                onClicked: addDialog.open()
            }
            MallowButton {
                objectName: "compatRefresh"
                theme: root.theme
                Layout.fillWidth: true
                enabled: !root.host.busy && !root.hasPlan
                text: qsTr("새로고침")
                onClicked: root.host.refresh()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                objectName: "compatDiscover"
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("설치된 앱 탐색")
                enabled: !root.host.busy && !root.hasPlan
                onClicked: discoveryDialog.open()
            }
            MallowButton {
                objectName: "compatDiscoverScopes"
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("Bottles · Distrobox")
                enabled: !root.host.busy && !root.hasPlan
                onClicked: scopedDialog.open()
            }
        }
        MallowButton {
            objectName: "compatSetup"
            theme: root.theme
            Layout.fillWidth: true
            text: qsTr("런타임 준비")
            enabled: !root.host.busy && !root.hasPlan
            onClicked: setupDialog.open()
        }
        MallowButton {
            objectName: "compatVM"
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.vmControlInfo.active ? qsTr("실행 중인 가상 머신 관리") : qsTr("가상 머신 (QEMU)")
            enabled: !root.host.busy && !root.hasPlan && (!root.host.running || root.host.vmControlInfo.active)
            onClicked: {
                if (root.host.vmControlInfo.active)
                    vmControlDialog.open()
                else
                    vmDialog.open()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                objectName: "compatAudit"
                theme: root.theme
                Layout.fillWidth: true
                enabled: !root.host.busy && !root.hasPlan
                text: qsTr("등록 상태 점검")
                onClicked: root.host.auditRegistrations()
            }
            CheckBox {
                id: repairOnly
                enabled: !!root.audit.counts
                text: qsTr("복구 필요만")
                onEnabledChanged: if (!enabled) checked = false
            }
        }
        MallowLabel {
            objectName: "compatAuditSummary"
            theme: root.theme
            Layout.fillWidth: true
            visible: !!root.audit.counts
            text: root.audit.counts ? qsTr("등록 일치 %1 · 복구 필요 %2 · 읽기 오류 %3 (점검 시점)")
                .arg(root.audit.counts.matched).arg(root.audit.counts["needs-repair"]).arg(root.audit.counts.invalid) : ""
            wrapMode: Text.Wrap
        }
        ListView {
            id: listing
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            model: root.host.apps.filter(row => (row.name + " " + row.engine)
                .toLocaleLowerCase().includes(search.text.toLocaleLowerCase())
                && (!repairOnly.checked || root.auditRows[row.id] === "needs-repair"))
            delegate: MallowCard {
                id: card
                required property var modelData
                required property int index
                theme: root.theme
                width: listing.width
                height: content.implicitHeight + 20
                ColumnLayout {
                    id: content
                    anchors.fill: parent
                    anchors.margins: 10
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        heading: true
                        text: card.modelData.name
                        wrapMode: Text.WrapAnywhere
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: card.modelData.engine
                            + (root.auditRows[card.modelData.id] === "needs-repair" ? qsTr(" · 복구 필요")
                            : root.auditRows[card.modelData.id] === "matched" ? qsTr(" · 등록 정보 일치") : "")
                    }
                    MallowButton {
                        objectName: "compatRepair" + card.index
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("등록 복구 / 실행 경로 변경")
                        enabled: !root.host.busy && !root.host.running && !root.hasPlan
                        onClicked: {
                            if (root.host.openRepair(card.modelData.id))
                                repairDialog.open()
                        }
                    }
                    MallowButton {
                        objectName: "compatDiagnostic" + card.index
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("호환성 및 의존성 진단")
                        enabled: !root.host.busy && !root.hasPlan
                        onClicked: {
                            if (root.host.diagnoseApp(card.modelData.id))
                                diagnosticDialog.open()
                        }
                    }
                    MallowButton {
                        objectName: "compatMenu" + card.index
                        theme: root.theme
                        Layout.fillWidth: true
                        text: qsTr("메뉴 런처 관리")
                        enabled: !root.host.busy && !root.hasPlan
                        onClicked: {
                            launcherDialog.appId = card.modelData.id
                            launcherDialog.open()
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        MallowButton {
                            objectName: "compatPlan" + card.index
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("실행 계획")
                            enabled: !root.host.busy && !root.host.running && !root.hasPlan
                            onClicked: root.host.prepareLaunch(card.modelData.id)
                        }
                        MallowButton {
                            objectName: "compatRemove" + card.index
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("등록 해제")
                            enabled: !root.host.busy && !root.hasPlan
                            onClicked: {
                                removeDialog.appId = card.modelData.id
                                removeDialog.appName = card.modelData.name
                                removeDialog.open()
                            }
                        }
                    }
                }
            }
            ScrollBar.vertical: ScrollBar {}
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            visible: listing.count === 0 && !root.host.busy
            text: qsTr("표시할 앱이 없습니다. 앱 등록에서 기존 프로그램을 추가하세요.")
            wrapMode: Text.Wrap
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            visible: root.host.invalidCount > 0
            text: qsTr("읽을 수 없는 등록 %1개 (자동 삭제하지 않음)").arg(root.host.invalidCount)
            wrapMode: Text.Wrap
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.busy ? qsTr("앱 정보를 확인하는 중…") : root.host.status
            wrapMode: Text.WrapAnywhere
            Accessible.role: Accessible.AlertMessage
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            visible: root.host.running
            text: qsTr("호환 실행 호출 진행 중")
        }
    }
    onHasPlanChanged: {
        if (hasPlan && !planDialog.visible)
            planDialog.open()
        else if (!hasPlan && planDialog.visible)
            planDialog.close()
    }
    CompatVMControlDialog {
        id: vmControlDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
    }
    CompatVMDialog {
        id: vmDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
    }
    CompatRepairDialog {
        id: repairDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
    }
    CompatDiagnosticDialog {
        id: diagnosticDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
    }
    CompatSetupDialog {
        id: setupDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
    }
    CompatScopedDialog {
        id: scopedDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
    }
    CompatDiscoveryDialog {
        id: discoveryDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
    }
    MallowConfirmDialog {
        id: addDialog
        parent: Overlay.overlay
        theme: root.theme
        title: qsTr("기존 앱 등록")
        width: Math.min(560, parent.width - 24)
        height: Math.min(600, parent.height - 24)
        confirmationText: qsTr("등록")
        confirmationVisible: nameField.text.trim().length > 0 && targetField.text.length > 0
            && engineBox.currentIndex >= 0 && (!needsPrefix || prefixField.text.length > 0)
            && !nameField.inputMethodComposing && !targetField.inputMethodComposing
            && !prefixField.inputMethodComposing && !sysrootField.inputMethodComposing && !root.host.busy
            && profileFields.valid
        readonly property var engine: engineBox.currentIndex >= 0
            ? root.host.engines[engineBox.currentIndex] : null
        readonly property bool needsPrefix: !!engine && engine.prefix
        readonly property bool supportsSysroot: !!engine && engine.supports_sysroot
        onOpened: {
            nameField.text = ""
            targetField.text = ""
            prefixField.text = ""
            sysrootField.text = ""
            profileFields.reset(null)
            engineBox.currentIndex = -1
        }
        onAccepted: {
            if (engine)
                root.host.registerApp(nameField.text, engine.id, targetField.text,
                                      needsPrefix ? prefixField.text : "",
                                      supportsSysroot ? sysrootField.text : "", profileFields.profileJson)
        }
        contentItem: ScrollView {
            id: addScroll
            clip: true
            contentWidth: availableWidth
            ColumnLayout {
                width: addScroll.availableWidth
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("이미 준비된 프로그램만 등록합니다. 설치하거나 실행하지 않습니다.")
                    wrapMode: Text.Wrap
                }
                MallowField {
                    id: nameField
                    objectName: "compatName"
                    theme: root.theme
                    Layout.fillWidth: true
                    placeholderText: qsTr("앱 이름")
                    Accessible.name: placeholderText
                    maximumLength: 120
                }
                ComboBox {
                    id: engineBox
                    objectName: "compatEngine"
                    Layout.fillWidth: true
                    Layout.minimumHeight: root.theme.target
                    model: root.host.engines
                    textRole: "id"
                    currentIndex: -1
                    displayText: currentIndex < 0 ? qsTr("실행 엔진 선택") : currentText
                    Accessible.name: qsTr("실행 엔진 선택")
                }
                MallowField {
                    id: targetField
                    objectName: "compatTarget"
                    theme: root.theme
                    Layout.fillWidth: true
                    placeholderText: !addDialog.engine ? qsTr("실행 대상")
                        : addDialog.engine.target === "file" ? qsTr("프로그램 절대 경로")
                        : addDialog.engine.target === "scope" ? qsTr("환경/프로그램")
                        : qsTr("설치된 앱 ID 또는 ref")
                    Accessible.name: placeholderText
                    maximumLength: 4096
                }
                MallowField {
                    id: prefixField
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: addDialog.needsPrefix
                    placeholderText: qsTr("기존 Wine 환경 절대 경로")
                    Accessible.name: placeholderText
                    maximumLength: 4096
                }
                MallowField {
                    id: sysrootField
                    objectName: "compatGuestSysroot"
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: addDialog.supportsSysroot
                    placeholderText: qsTr("QEMU 게스트 sysroot 절대 경로 (선택)")
                    Accessible.name: placeholderText
                    maximumLength: 4096
                }
                CompatLaunchProfileFields {
                    id: profileFields
                    objectPrefix: "compatAddProfile"
                    theme: root.theme
                    Layout.fillWidth: true
                    supported: !!addDialog.engine && addDialog.engine.supports_profile
                    python: !!addDialog.engine && addDialog.engine.id === "python"
                    enabled: !root.host.busy
                    visible: supported
                }
            }
        }
    }
    MallowConfirmDialog {
        id: planDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(600, parent.width - 24)
        height: Math.min(560, parent.height - 24)
        title: qsTr("앱 실행 계획 확인")
        confirmationText: qsTr("실행 요청")
        confirmationVisible: root.hasPlan && !root.host.busy && !root.host.running
        onAccepted: root.host.confirmLaunch()
        onRejected: root.host.discardPlan()
        contentItem: ScrollView {
            id: planScroll
            clip: true
            contentWidth: availableWidth
            ColumnLayout {
                width: planScroll.availableWidth
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    heading: true
                    text: root.host.plan.engine || ""
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: (root.host.plan.argv || []).map(arg => JSON.stringify(arg)).join("\n")
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: JSON.stringify(root.host.plan.environment || ({}), null, 2)
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: !!root.host.plan.cwd || !!root.host.plan.python_venv
                    text: qsTr("작업 폴더: %1\nPython 가상환경: %2").arg(root.host.plan.cwd || qsTr("기본"))
                        .arg(root.host.plan.python_venv || qsTr("기본"))
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("신뢰하는 프로그램만 실행하세요. 실행은 사용자 파일을 변경할 수 있으며 보안 격리 또는 실제 호환성을 보장하지 않습니다.")
                    wrapMode: Text.Wrap
                }
            }
        }
    }
    MallowConfirmDialog {
        id: launcherDialog
        property string appId: ""
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(480, parent.width - 24)
        title: qsTr("앱 메뉴 런처")
        confirmationText: qsTr("등록")
        onAccepted: root.host.manageAppLauncher(appId, "register")
        contentItem: ColumnLayout {
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("메뉴에서 이 앱의 실행 계획을 엽니다. 자동 실행하지 않습니다. 앱 등록 해제 전에 런처를 제거하세요.")
                wrapMode: Text.Wrap
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("런처 제거")
                onClicked: {
                    root.host.manageAppLauncher(launcherDialog.appId, "remove")
                    launcherDialog.reject()
                }
            }
        }
    }
    MallowConfirmDialog {
        id: removeDialog
        property string appId: ""
        property string appName: ""
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(480, parent.width - 24)
        title: qsTr("앱 등록 해제")
        message: qsTr("%1의 등록만 해제합니다. 원본 프로그램과 데이터는 삭제하지 않습니다.").arg(appName)
        confirmationText: qsTr("등록 해제")
        onAccepted: root.host.unregisterApp(appId)
    }
}
