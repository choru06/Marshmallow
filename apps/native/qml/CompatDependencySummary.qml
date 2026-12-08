import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: root
    required property var theme
    required property var details
    spacing: 4
    MallowLabel {
        theme: root.theme
        Layout.fillWidth: true
        heading: true
        text: qsTr("의존성 메타데이터 (실행 미검증)")
    }
    MallowLabel {
        theme: root.theme
        Layout.fillWidth: true
        text: root.details.status === "parsed" ? qsTr("직접 선언된 정보만 표시합니다. 누락 여부 또는 실제 동작은 미확인입니다.")
            : qsTr("의존성 정보를 읽을 수 없습니다.")
        wrapMode: Text.Wrap
    }
    MallowLabel {
        theme: root.theme
        Layout.fillWidth: true
        visible: !!root.details.interpreter
        text: qsTr("ELF 로더: %1").arg(root.details.interpreter || "")
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: root.theme
        Layout.fillWidth: true
        visible: (root.details.libraries || []).length > 0
        text: qsTr("직접 라이브러리 (%1개): %2").arg((root.details.libraries || []).length)
            .arg((root.details.libraries || []).slice(0, 16).join(", ") + ((root.details.libraries || []).length > 16 ? " …" : ""))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: root.theme
        Layout.fillWidth: true
        visible: (root.details.abis || []).length > 0
        text: qsTr("APK 네이티브 ABI: %1").arg((root.details.abis || []).join(", "))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: root.theme
        Layout.fillWidth: true
        visible: (root.details.component_candidates || []).length > 0
        text: qsTr("Windows 구성요소 검토 후보: %1").arg((root.details.component_candidates || []).map(row => row.label).join(", "))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    Repeater {
        model: root.details.hints || []
        delegate: MallowLabel {
            required property var modelData
            theme: root.theme
            Layout.fillWidth: true
            text: modelData.message
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
    }
}
