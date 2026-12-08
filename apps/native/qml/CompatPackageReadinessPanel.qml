import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: panel
    required property var theme
    required property var report
    readonly property var hints: report.host_hints || ({})
    readonly property var runtime: report.runtime || ({})
    readonly property var apk: report.apk || ({})
    spacing: 6
    function describe(value) {
        switch (value) {
        case "reported-running": return qsTr("세션·컨테이너 실행 보고")
        case "not-running-or-frozen": return qsTr("세션 또는 컨테이너 중지/동결 보고")
        case "reported-app": return qsTr("선택한 Android 앱이 목록에 보고됨")
        case "not-in-reported-apps": return qsTr("조회된 앱 목록에 없음 (미설치 확정 아님)")
        case "reported-ref": return qsTr("정확한 설치 참조 보고")
        case "single-reported-ref": return qsTr("기본 사용자·시스템 범위에서 참조 하나 보고")
        case "multiple-reported-refs": return qsTr("여러 설치 참조 보고: 범위를 직접 선택하세요")
        case "incomplete-scope-observation": return qsTr("설치 범위 조회 불완전")
        case "not-in-reported-refs": return qsTr("조회 범위에 일치하는 참조가 없음")
        case "reported-in-selected-scope": return qsTr("선택 범위에 런타임 참조 보고")
        case "not-in-selected-scope": return qsTr("선택 범위에 없음 (다른 범위는 미확인)")
        case "command-missing": return qsTr("런타임 명령 없음")
        case "command-changed": return qsTr("조회 중 명령 파일 변경")
        case "command-unavailable": return qsTr("명령 파일 확인 불가")
        case "root-refused": return qsTr("일반 사용자로 조회하세요")
        case "timeout": return qsTr("조회 시간 초과")
        case "socket-observed": return qsTr("소켓 메타데이터 관측")
        case "observed": return qsTr("관측됨")
        case "not-observed": return qsTr("관측되지 않음 (부재 확정 아님)")
        case "inherited-fd-unchecked": return qsTr("상속된 FD는 미검사")
        case "invalid-environment": return qsTr("환경 변수 확인 필요")
        case "exact-host-abi-reported": return qsTr("호스트와 동일한 ABI 이름이 APK에 있음")
        case "no-exact-host-abi-reported": return qsTr("동일한 호스트 ABI 이름이 APK에 없음")
        case "no-native-abi-reported": return qsTr("알려진 ABI 디렉터리 미보고")
        case "host-abi-unknown": return qsTr("호스트 ABI 비교 불가")
        default: return qsTr("확인 불가: %1").arg(value || "—")
        }
    }
    MallowLabel {
        objectName: "compatPackageReadinessStatus"
        theme: panel.theme
        Layout.fillWidth: true
        heading: true
        text: qsTr("패키지 준비 상태: %1").arg(panel.describe(panel.report.status))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: !!panel.report.session || !!panel.report.container || !!panel.report.observation
        text: qsTr("세션: %1 · 컨테이너: %2\n관측: %3")
            .arg(panel.report.session || "—").arg(panel.report.container || "—")
            .arg(panel.report.observation || panel.report.status || "—")
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: !!panel.hints.wayland
        text: qsTr("Wayland: %1\nBinder 후보: %2\n기본 시스템 이미지: %3 · 벤더 이미지: %4")
            .arg(panel.describe(panel.hints.wayland)).arg(panel.describe(panel.hints.binder))
            .arg(panel.describe(panel.hints.default_system_image)).arg(panel.describe(panel.hints.default_vendor_image))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: !!panel.apk.abi_hint
        text: qsTr("APK ABI: %1 · 호스트: %2\n%3\n게스트 ABI, 번역 계층, 서명 및 설치 성공은 미검증입니다.")
            .arg((panel.apk.native_abis || []).join(", ") || "—").arg(panel.apk.host_architecture || "—")
            .arg(panel.describe(panel.apk.abi_hint))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: !!panel.report.sources
        text: qsTr("사용자 범위: %1 · 기본 시스템 범위: %2").arg(((panel.report.sources || ({})).user || ({})).status || "—")
            .arg(((panel.report.sources || ({})).system || ({})).status || "—")
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: (panel.report.matches || []).length > 0
        text: qsTr("보고된 참조 %1개:\n%2").arg((panel.report.matches || []).length)
            .arg((panel.report.matches || []).slice(0, 12).map(row => row.engine + " · " + row.target).join("\n"))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: !!panel.report.suggested_route
        text: panel.report.suggested_route ? qsTr("명시적 등록 후보: %1 · %2 (자동 변경하지 않음)")
            .arg(panel.report.suggested_route.engine).arg(panel.report.suggested_route.target) : ""
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: !!panel.runtime.status
        text: qsTr("필요 런타임: %1\n%2 · 범위: %3 · 관측: %4")
            .arg(panel.runtime.ref || "—").arg(panel.describe(panel.runtime.status)).arg(panel.runtime.scope || "—")
            .arg(panel.runtime.observation || "—")
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: !!panel.report.session_start_hint
        text: qsTr("현재 관측 기준의 세션 시작 후보: waydroid session start (일반 사용자 터미널에서 직접 검토)")
        wrapMode: Text.Wrap
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        text: qsTr("읽기 전용 관측입니다. 앱 설치·세션 시작·자동 엔진 변경을 요청하지 않으며 실제 실행 호환성을 보장하지 않습니다.")
        wrapMode: Text.Wrap
    }
    MallowButton {
        theme: panel.theme
        Layout.fillWidth: true
        visible: !!panel.report.documentation
        text: qsTr("공식 준비 안내")
        onClicked: Qt.openUrlExternally(panel.report.documentation)
    }
}
