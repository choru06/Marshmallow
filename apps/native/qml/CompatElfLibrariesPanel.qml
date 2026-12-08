import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: panel
    required property var theme
    required property var report
    readonly property var rows: report.dependencies || []
    readonly property var counts: report.counts || ({})
    readonly property var loader: report.loader || ({})
    readonly property var ordered: rows.filter(r => r.status !== "candidate-observed" || r.abi_mismatch_count || r.unsupported_count)
        .concat(rows.filter(r => r.status === "candidate-observed" && !r.abi_mismatch_count && !r.unsupported_count))
    spacing: 5
    function describe(value) {
        switch (value) {
        case "observed": return qsTr("후보 관측")
        case "review-needed": return qsTr("추가 검토 필요")
        case "limited": return qsTr("검사 범위 또는 시간 한도 도달")
        case "candidate-observed": return qsTr("ABI 일치 후보 관측")
        case "multiple-candidates": return qsTr("여러 후보 존재 · 선택 미확정")
        case "not-observed": return qsTr("검색한 위치에서 미관측")
        case "abi-mismatch-observed": return qsTr("CPU/class/endian 불일치 관측")
        case "unreadable-or-unsupported": return qsTr("읽기 불가 또는 미지원 후보")
        case "metadata-matched": return qsTr("로더 메타데이터 일치")
        case "no-pt-interp": return qsTr("PT_INTERP 미지정")
        case "unavailable-or-mismatched": return qsTr("로더 확인 불가 또는 불일치")
        default: return qsTr("확인 불가")
        }
    }
    MallowLabel {
        objectName: "compatElfLibrariesStatus"
        theme: panel.theme
        Layout.fillWidth: true
        heading: true
        text: qsTr("ELF 공유 라이브러리: %1").arg(panel.describe(panel.report.status))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: !!panel.report.target
        text: qsTr("환경: %1\n로더: %2\n객체 %3개 · 의존 관계 %4개")
            .arg(panel.report.sysroot || qsTr("호스트"))
            .arg(panel.describe(panel.loader.status)).arg((panel.report.objects || []).length).arg(panel.rows.length)
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.rows.length > 0
        text: qsTr("일치 후보 %1 · 복수 %2 · 미관측 %3 · ABI 불일치 %4 · 확인 불가 %5")
            .arg(panel.counts["candidate-observed"] || 0).arg(panel.counts["multiple-candidates"] || 0)
            .arg(panel.counts["not-observed"] || 0).arg(panel.counts["abi-mismatch-observed"] || 0)
            .arg(panel.counts["unreadable-or-unsupported"] || 0)
        wrapMode: Text.Wrap
    }
    Repeater {
        model: panel.ordered.slice(0, 16)
        delegate: MallowLabel {
            required property var modelData
            theme: panel.theme
            Layout.fillWidth: true
            text: modelData.object + " → " + modelData.name + "\n" + panel.describe(modelData.status)
                + ((modelData.candidates || []).length ? "\n" + modelData.candidates.slice(0, 3).join("\n") : "")
                + (modelData.candidates.length > 3 ? qsTr("\n외 후보 %1개").arg(modelData.candidates.length - 3) : "")
                + (modelData.abi_mismatch_count || modelData.unsupported_count
                    ? qsTr("\n불일치 위치 %1 · 미지원 위치 %2").arg(modelData.abi_mismatch_count).arg(modelData.unsupported_count) : "")
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
        }
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.rows.length > 16
        text: qsTr("검토 우선 16개 관계를 표시합니다. 전체 관측 결과: runtime check-libraries CLI")
        wrapMode: Text.Wrap
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        text: qsTr("미관측은 미설치 확정이 아닙니다. 실제 로더 선택, ABI 세부 변형·심볼 버전, 캐시, 동적 로딩, 앱 호환성은 검증하지 않았습니다. 실행·설치하지 않습니다.")
        wrapMode: Text.Wrap
    }
}
