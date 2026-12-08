import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property var host
    readonly property var info: host.vmInfo
    readonly property var plan: info.plan || ({})
    readonly property bool hasPlan: !!plan.request
    property string selectedProfileId: ""
    property bool showBackup: false
    readonly property var selectedProfile: (info.profiles || []).find(row => row.id === selectedProfileId) || null
    objectName: "compatVMDialog"
    width: Math.min(680, parent.width - 24)
    height: Math.min(660, parent.height - 24)
    title: hasPlan ? qsTr("가상 머신 실행 계획 확인") : qsTr("x86-64 가상 머신")
    cancelText: qsTr("닫기")
    confirmationText: qsTr("가상 머신 시작")
    confirmationVisible: hasPlan && !host.busy && !host.running
    onOpened: {
        selectedProfileId = ""
        showBackup = false
        backupOffline.checked = false
        backupSource.text = ""
        backupTarget.text = ""
        backupName.text = ""
        profiles.currentIndex = -1
        host.diagnoseVM()
    }
    onAccepted: host.confirmVM()
    onClosed: host.cancelVM()

    contentItem: ScrollView {
        id: scroll
        clip: true
        contentWidth: availableWidth
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 8
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("QEMU: %1 · KVM: %2").arg(dialog.info.status || "—").arg(dialog.info.kvm || "—")
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("swtpm: %1 · 선택적 TPM 2.0").arg(dialog.info.swtpm || "—")
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("x86-64 BIOS/UEFI PC입니다. 네트워크, 공유 폴더, USB 패스스루는 연결하지 않습니다. 선택적으로 소프트웨어 TPM 2.0을 연결합니다. Secure Boot는 검증되지 않았습니다.")
                wrapMode: Text.Wrap
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: !dialog.hasPlan
                MallowLabel {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    heading: true
                    text: qsTr("저장한 가상 머신")
                }
                ComboBox {
                    id: profiles
                    objectName: "compatVMProfiles"
                    Layout.fillWidth: true
                    Layout.minimumHeight: dialog.theme.target
                    model: dialog.info.profiles || []
                    textRole: "name"
                    valueRole: "id"
                    currentIndex: -1
                    displayText: currentIndex < 0 ? qsTr("저장한 설정 선택") : currentText
                    Accessible.name: qsTr("저장한 가상 머신 선택")
                    onActivated: dialog.selectedProfileId = currentValue
                }
                MallowLabel {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    visible: (dialog.info.invalid_profiles || 0) > 0
                    text: qsTr("읽을 수 없는 등록 %1개 (자동 삭제하지 않음)").arg(dialog.info.invalid_profiles || 0)
                    wrapMode: Text.Wrap
                }
                MallowButton {
                    objectName: "compatVMPrepareSaved"
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("저장한 설정 실행 계획")
                    enabled: !dialog.host.busy && !dialog.host.running && !!dialog.selectedProfile
                    onClicked: dialog.host.prepareSavedVM(dialog.selectedProfileId)
                }
                MallowButton {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("새 설정으로 불러오기")
                    enabled: !dialog.host.busy && !!dialog.selectedProfile
                    onClicked: {
                        const request = dialog.selectedProfile.request
                        disk.text = request.disk
                        iso.text = request.iso
                        memory.text = String(request.memory_mib)
                        cpus.text = String(request.vcpus)
                        accelerator.currentIndex = request.accelerator === "kvm" ? 1 : 0
                        firmware.currentIndex = request.firmware === "uefi" ? 1 : 0
                        code.text = request.firmware_code || ""
                        variables.text = request.firmware_vars || ""
                        tpmState.text = request.tpm_state || ""
                        writable.checked = false
                        profileName.text = ""
                    }
                }
                MallowButton {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("선택한 설정 등록 해제 (미디어 보존)")
                    enabled: !dialog.host.busy && !!dialog.selectedProfile
                    onClicked: {
                        if (dialog.host.removeVMProfile(dialog.selectedProfileId)) {
                            dialog.selectedProfileId = ""
                            profiles.currentIndex = -1
                        }
                    }
                }
                MallowButton {
                    objectName: "compatVMBackupToggle"
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: dialog.showBackup ? qsTr("전체 백업 / 복구 접기") : qsTr("전체 백업 / 복구")
                    enabled: !dialog.host.busy && !dialog.host.running
                    onClicked: {
                        dialog.showBackup = !dialog.showBackup
                        backupOffline.checked = false
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: dialog.showBackup
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("저장된 VM의 디스크, ISO, UEFI, NVRAM 및 TPM 상태를 새 전용 폴더에 보존합니다. 게스트 메모리는 포함하지 않습니다. TPM 비밀 데이터가 포함될 수 있습니다.")
                        wrapMode: Text.Wrap
                    }
                    MallowField {
                        id: backupSource
                        theme: dialog.theme
                        Layout.fillWidth: true
                        placeholderText: qsTr("복구할 기존 백업 폴더 절대 경로")
                        Accessible.name: placeholderText
                        maximumLength: 4096
                    }
                    MallowField {
                        id: backupTarget
                        theme: dialog.theme
                        Layout.fillWidth: true
                        placeholderText: qsTr("새 백업/복구 폴더 절대 경로")
                        Accessible.name: placeholderText
                        maximumLength: 4096
                    }
                    MallowField {
                        id: backupName
                        theme: dialog.theme
                        Layout.fillWidth: true
                        placeholderText: qsTr("복구 시 새 VM 이름")
                        Accessible.name: placeholderText
                        maximumLength: 120
                    }
                    CheckBox {
                        id: backupOffline
                        Layout.fillWidth: true
                        text: qsTr("관련 VM을 모두 정상 종료했습니다.")
                        enabled: !dialog.host.busy && !dialog.host.running
                        onEnabledChanged: if (!enabled) checked = false
                    }
                    MallowButton {
                        objectName: "compatVMBackup"
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("선택한 VM 전체 백업")
                        enabled: backupOffline.enabled && backupOffline.checked
                            && !!dialog.selectedProfile && backupTarget.text.length > 0
                            && !backupTarget.inputMethodComposing
                        onClicked: {
                            if (dialog.host.backupVMProfile(dialog.selectedProfileId, backupTarget.text, true))
                                backupOffline.checked = false
                        }
                    }
                    MallowButton {
                        objectName: "compatVMRestore"
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("백업에서 새 VM 등록")
                        enabled: backupOffline.enabled && backupOffline.checked
                            && backupSource.text.length > 0 && backupTarget.text.length > 0
                            && backupName.text.trim().length > 0
                            && !backupSource.inputMethodComposing && !backupTarget.inputMethodComposing
                            && !backupName.inputMethodComposing
                        onClicked: {
                            if (dialog.host.restoreVMProfile(backupSource.text, backupTarget.text, backupName.text, true))
                                backupOffline.checked = false
                        }
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("기존 폴더는 덮어쓰지 않습니다. 실패한 새 폴더는 남을 수 있으며 자동 실행하지 않습니다. 백업은 서명 또는 암호화되지 않습니다.")
                        wrapMode: Text.Wrap
                    }
                }
                MallowLabel {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    heading: true
                    text: qsTr("새 가상 머신 설정")
                }
                MallowField {
                    id: disk
                    objectName: "compatVMDisk"
                    theme: dialog.theme
                    Layout.fillWidth: true
                    placeholderText: qsTr("선택 사항: .raw / .qcow2 디스크 절대 경로")
                    Accessible.name: placeholderText
                    maximumLength: 4096
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowField {
                        id: size
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: "32"
                        validator: IntValidator { bottom: 1; top: 2048 }
                        inputMethodHints: Qt.ImhDigitsOnly
                        Accessible.name: qsTr("새 디스크 크기 GiB")
                    }
                    MallowButton {
                        theme: dialog.theme
                        text: qsTr("새 디스크 생성 (GiB)")
                        enabled: !dialog.host.busy && !dialog.host.running && disk.text.length > 0 && size.acceptableInput
                            && (!disk.text.toLowerCase().endsWith(".qcow2") || dialog.info.qemu_img === "command-found")
                            && !disk.inputMethodComposing && !size.inputMethodComposing
                        onClicked: dialog.host.createVMDisk(disk.text, Number(size.text))
                    }
                }
                MallowLabel {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("종료된 디스크 복제 / 복구 · qemu-img: %1").arg(dialog.info.qemu_img || "—")
                    wrapMode: Text.Wrap
                }
                MallowField {
                    id: copyTarget
                    theme: dialog.theme
                    Layout.fillWidth: true
                    placeholderText: qsTr("새 복제본 절대 경로 (같은 형식)")
                    Accessible.name: placeholderText
                    maximumLength: 4096
                }
                CheckBox {
                    id: offline
                    Layout.fillWidth: true
                    text: qsTr("원본을 사용하는 모든 VM을 종료했습니다.")
                    onEnabledChanged: if (!enabled) checked = false
                    enabled: !dialog.host.busy && !dialog.host.running
                }
                MallowButton {
                    objectName: "compatVMCopyDisk"
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("새 디스크로 복제 (원본 유지)")
                    enabled: offline.enabled && offline.checked && dialog.info.qemu_img === "command-found"
                        && disk.text.length > 0 && copyTarget.text.length > 0
                        && !disk.inputMethodComposing && !copyTarget.inputMethodComposing
                    onClicked: {
                        if (dialog.host.copyVMDisk(disk.text, copyTarget.text, offline.checked))
                            offline.checked = false
                    }
                }
                MallowLabel {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("복제는 디스크만 포함합니다. UEFI NVRAM과 TPM 상태는 별도로 함께 백업하세요. 복제본으로 복구할 때는 새 설정으로 등록합니다.")
                    wrapMode: Text.Wrap
                }
                MallowField {
                    id: iso
                    objectName: "compatVMISO"
                    theme: dialog.theme
                    Layout.fillWidth: true
                    placeholderText: qsTr("선택 사항: .iso 부팅 미디어 절대 경로")
                    Accessible.name: placeholderText
                    maximumLength: 4096
                }
                MallowLabel {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("RAW와 QCOW2는 실제 데이터에 따라 호스트 공간을 사용합니다. 게스트가 쓰는 데이터만큼 호스트 저장 공간을 사용합니다. 중요한 디스크는 백업하세요.")
                    wrapMode: Text.Wrap
                }
                CheckBox {
                    id: writable
                    text: qsTr("선택한 디스크의 게스트 쓰기를 허용")
                    Layout.fillWidth: true
                    enabled: disk.text.length > 0
                    onEnabledChanged: if (!enabled) checked = false
                }
                MallowLabel {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("게스트 메모리 (MiB)")
                }
                MallowField {
                    id: memory
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: "2048"
                    validator: IntValidator { bottom: 512; top: 16384 }
                    inputMethodHints: Qt.ImhDigitsOnly
                    Accessible.name: qsTr("게스트 메모리 MiB")
                }
                MallowLabel {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("가상 CPU 수")
                }
                MallowField {
                    id: cpus
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: "2"
                    validator: IntValidator { bottom: 1; top: 16 }
                    inputMethodHints: Qt.ImhDigitsOnly
                    Accessible.name: qsTr("가상 CPU 수")
                }
                ComboBox {
                    id: accelerator
                    Layout.fillWidth: true
                    Layout.minimumHeight: dialog.theme.target
                    model: ["tcg", "kvm"]
                    Accessible.name: qsTr("가상화 가속 방식")
                }
                ComboBox {
                    id: firmware
                    objectName: "compatVMFirmware"
                    Layout.fillWidth: true
                    Layout.minimumHeight: dialog.theme.target
                    model: ["bios", "uefi"]
                    Accessible.name: qsTr("부팅 펌웨어")
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: firmware.currentText === "uefi"
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("신뢰하는 배포판의 일치하는 OVMF CODE/VARS 쌍을 지정하세요. VARS는 VM별로 분리해야 합니다. 기존 BIOS 디스크의 UEFI 부팅은 보장하지 않습니다.")
                        wrapMode: Text.Wrap
                    }
                    MallowField {
                        id: code
                        theme: dialog.theme
                        Layout.fillWidth: true
                        placeholderText: qsTr("OVMF CODE .fd 절대 경로")
                        Accessible.name: placeholderText
                        maximumLength: 4096
                    }
                    MallowField {
                        id: variables
                        theme: dialog.theme
                        Layout.fillWidth: true
                        placeholderText: qsTr("VM 전용 VARS .fd 절대 경로")
                        Accessible.name: placeholderText
                        maximumLength: 4096
                    }
                    MallowField {
                        id: template
                        theme: dialog.theme
                        Layout.fillWidth: true
                        placeholderText: qsTr("새 VARS의 원본 템플릿 .fd")
                        Accessible.name: placeholderText
                        maximumLength: 4096
                    }
                    MallowButton {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("새 VM 전용 NVRAM 복사")
                        enabled: !dialog.host.busy && variables.text.length > 0 && template.text.length > 0
                            && !variables.inputMethodComposing && !template.inputMethodComposing
                        onClicked: dialog.host.createVMVars(template.text, variables.text)
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("TPM 2.0 (선택 사항) · swtpm: %1").arg(dialog.info.swtpm || "—")
                        wrapMode: Text.Wrap
                    }
                    MallowField {
                        id: tpmState
                        objectName: "compatVMTpmState"
                        theme: dialog.theme
                        Layout.fillWidth: true
                        placeholderText: qsTr("VM 전용 TPM 상태 폴더 절대 경로")
                        Accessible.name: placeholderText
                        maximumLength: 4096
                    }
                    MallowButton {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("새 TPM 상태 폴더 생성")
                        enabled: !dialog.host.busy && tpmState.text.length > 0 && !tpmState.inputMethodComposing
                        onClicked: dialog.host.createVMTpm(tpmState.text)
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("빈 경로는 TPM 미사용입니다. TPM 상태, NVRAM, 디스크를 함께 백업하고 다른 VM과 공유하지 마세요.")
                        wrapMode: Text.Wrap
                    }
                }
                MallowField {
                    id: profileName
                    objectName: "compatVMProfileName"
                    theme: dialog.theme
                    Layout.fillWidth: true
                    placeholderText: qsTr("저장할 설정 이름")
                    Accessible.name: placeholderText
                    maximumLength: 120
                }
                MallowButton {
                    objectName: "compatVMSave"
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("현재 설정 저장 (실행하지 않음)")
                    enabled: planButton.enabled && profileName.text.trim().length > 0
                        && !profileName.inputMethodComposing
                    onClicked: dialog.host.saveVMProfile(profileName.text, disk.text, iso.text,
                        Number(memory.text), Number(cpus.text), accelerator.currentText, writable.checked,
                        firmware.currentText, firmware.currentText === "uefi" ? code.text : "",
                        firmware.currentText === "uefi" ? variables.text : "",
                        firmware.currentText === "uefi" ? tpmState.text : "")
                }
                MallowButton {
                    id: planButton
                    objectName: "compatVMPlan"
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: qsTr("실행 계획 확인")
                    enabled: !dialog.host.busy && !dialog.host.running && dialog.info.status === "command-found"
                        && (accelerator.currentText === "tcg" || dialog.info.kvm === "api-available")
                        && (disk.text.length > 0 || iso.text.length > 0)
                        && (disk.text.length > 0 ? writable.checked : !writable.checked)
                        && (firmware.currentText !== "uefi" || (code.text.length > 0 && variables.text.length > 0
                            && !code.inputMethodComposing && !variables.inputMethodComposing))
                        && (firmware.currentText !== "uefi" || tpmState.text.length === 0
                            || (dialog.info.swtpm === "command-found" && !tpmState.inputMethodComposing))
                        && memory.acceptableInput && cpus.acceptableInput
                        && !disk.inputMethodComposing && !iso.inputMethodComposing
                        && !memory.inputMethodComposing && !cpus.inputMethodComposing
                    onClicked: dialog.host.prepareVM(disk.text, iso.text, Number(memory.text),
                                                   Number(cpus.text), accelerator.currentText, writable.checked,
                                                   firmware.currentText, firmware.currentText === "uefi" ? code.text : "",
                                                   firmware.currentText === "uefi" ? variables.text : "",
                        firmware.currentText === "uefi" ? tpmState.text : "")
                }
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.hasPlan
                text: dialog.hasPlan ? JSON.stringify(dialog.plan.request, null, 2) : ""
                wrapMode: Text.WrapAnywhere
                textFormat: Text.PlainText
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.hasPlan
                text: dialog.hasPlan ? qsTr("메모리 여유: %1 (추정)").arg(dialog.plan.memory.status) : ""
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.hasPlan
                text: dialog.hasPlan ? dialog.plan.argv.map(a => JSON.stringify(a)).join("\n") : ""
                wrapMode: Text.WrapAnywhere
                textFormat: Text.PlainText
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.hasPlan
                text: dialog.plan.warning || ""
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.hasPlan
                text: qsTr("앱 센터 전용 QMP 제어 채널이 추가됩니다. 공개 포트 또는 재접속 소켓은 만들지 않습니다.")
                wrapMode: Text.Wrap
            }
            MallowButton {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.hasPlan
                text: qsTr("계획 취소 및 수정")
                onClicked: dialog.host.cancelVM()
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: dialog.host.busy ? qsTr("확인 중…") : dialog.host.status
                wrapMode: Text.WrapAnywhere
                Accessible.role: Accessible.AlertMessage
            }
        }
    }
}
