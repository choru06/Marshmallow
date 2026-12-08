import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: fields
    required property var theme
    property bool supported: false
    property bool python: false
    property string objectPrefix: "compatProfile"
    readonly property var parsedArgs: {
        try {
            const value = JSON.parse(argsField.text)
            return Array.isArray(value) && value.length <= 32 && value.every(a => typeof a === "string") ? value : null
        } catch (e) {
            return null
        }
    }
    readonly property bool valid: !supported || (parsedArgs !== null
        && !argsField.inputMethodComposing && !cwdField.inputMethodComposing
        && (!python || !venvField.inputMethodComposing))
    readonly property string profileJson: JSON.stringify({
        args: supported ? parsedArgs : [],
        cwd: supported && cwdField.text.length ? cwdField.text : null,
        venv: supported && python && venvField.text.length ? venvField.text : null
    })
    function reset(profile) {
        const value = profile || ({})
        argsField.text = JSON.stringify(value.args || [])
        cwdField.text = value.cwd || ""
        venvField.text = value.venv || ""
    }
    MallowLabel {
        theme: fields.theme
        Layout.fillWidth: true
        heading: true
        text: qsTr("앱별 실행 설정 (선택)")
    }
    MallowLabel {
        theme: fields.theme
        Layout.fillWidth: true
        text: qsTr("인수는 JSON 문자열 배열로 입력하세요. 비밀번호나 토큰을 입력하지 마세요. 기본값은 빈 배열과 빈 폴더 경로입니다.")
        wrapMode: Text.Wrap
    }
    MallowField {
        id: argsField
        objectName: fields.objectPrefix + "Arguments"
        theme: fields.theme
        Layout.fillWidth: true
        maximumLength: 32768
        text: "[]"
        placeholderText: qsTr('예: ["--project", "내 파일"]')
        Accessible.name: qsTr("실행 인수 JSON 배열")
    }
    MallowLabel {
        theme: fields.theme
        Layout.fillWidth: true
        visible: fields.parsedArgs === null
        text: qsTr("최대 32개 문자열의 JSON 배열을 입력해 주세요.")
        wrapMode: Text.Wrap
    }
    MallowField {
        id: cwdField
        objectName: fields.objectPrefix + "Cwd"
        theme: fields.theme
        Layout.fillWidth: true
        maximumLength: 4096
        placeholderText: qsTr("작업 디렉터리 절대 경로 (선택)")
        Accessible.name: placeholderText
    }
    MallowField {
        id: venvField
        objectName: fields.objectPrefix + "Venv"
        theme: fields.theme
        Layout.fillWidth: true
        visible: fields.python
        maximumLength: 4096
        placeholderText: qsTr("기존 Python 가상환경 절대 경로 (선택)")
        Accessible.name: placeholderText
    }
}
