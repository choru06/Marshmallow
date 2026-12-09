import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property var host
    signal dismissed()
    objectName: "filesPropertiesDialog"
    parent: Overlay.overlay
    width: Math.min(620, parent.width - 32)
    height: Math.min(540, parent.height - 32)
    title: qsTr("속성")
    cancelText: qsTr("닫기")
    confirmationVisible: false
    onClosed: { host.cancelPreview(); dismissed() }
    onAboutToHide: host.stopPreviewWork()
    function details(data) {
        if (data.kind !== "file" && data.kind !== "directory") return ""
        const folder = data.kind === "directory"
        const lines = [
            qsTr("종류: %1").arg(folder ? qsTr("폴더") : qsTr("일반 파일")),
            qsTr("경로: %1").arg(data.path),
            qsTr("크기: %1 B").arg(data.sizeBytes.replace(/\B(?=(\d{3})+(?!\d))/g, ",")),
            qsTr("할당 크기: %1 B").arg(data.allocatedBytes.replace(/\B(?=(\d{3})+(?!\d))/g, ","))
        ]
        if (folder) {
            lines.push(qsTr("일반 파일: %1개 · 하위 폴더: %2개").arg(data.files).arg(data.folders))
            lines.push(qsTr("파일 경로별 집계 · 숨김 파일 포함"))
        }
        lines.push(qsTr("수정 시각: %1").arg(data.modified))
        lines.push(qsTr("권한 비트: %1").arg(data.permissions))
        lines.push(qsTr("소유자 UID: %1 · 그룹 GID: %2").arg(data.uid).arg(data.gid))
        return lines.join("\n\n")
    }
    contentItem: ColumnLayout {
        spacing: 8
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: dialog.host.preview.name || ""
            wrapMode: Text.NoWrap
            elide: Text.ElideMiddle
        }
        MallowLabel {
            objectName: "filesPropertiesStatus"
            theme: dialog.theme
            Layout.fillWidth: true
            visible: text.length > 0
            Accessible.role: Accessible.AlertMessage
            text: {
                const data = dialog.host.preview
                if (data.kind === "loading") return qsTr("속성을 조사하는 중…")
                if (data.kind === "error") return data.message
                if (!data.partial) return ""
                const reasons = []
                if (data.limited) reasons.push(qsTr("조회 한도 도달"))
                if (data.skipped) reasons.push(qsTr("제외·확인 불가 %1개").arg(data.skipped))
                if (data.changed) reasons.push(qsTr("조회 중 변경 감지"))
                return qsTr("부분 집계 · %1").arg(reasons.join(" · "))
            }
        }
        ScrollView {
            visible: dialog.host.preview.kind === "file" || dialog.host.preview.kind === "directory"
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            clip: true
            MallowTextArea {
                objectName: "filesPropertiesDetails"
                theme: dialog.theme
                readOnly: true
                textFormat: TextEdit.PlainText
                text: dialog.details(dialog.host.preview)
                Accessible.name: qsTr("읽기 전용 파일 및 폴더 속성")
            }
        }
        Item {
            Layout.fillHeight: true
            visible: dialog.host.preview.kind !== "file" && dialog.host.preview.kind !== "directory"
        }
    }
}
