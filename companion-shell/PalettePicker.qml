// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "SessionExtrasLogic.js" as Logic

ColumnLayout {
    id: picker
    required property var theme
    property string artwork: ""
    readonly property bool localArtwork: theme.mediaArtworkMode !== "off" && /^file:\/\/(?:\/|localhost\/)/i.test(artwork)
    property var suggestions: []
    property int selectedIndex: 0
    readonly property var suggestion: suggestions.length > selectedIndex ? suggestions[selectedIndex] : null
    property bool coverRequest: false
    property bool coverStale: false
    property string requestedArtwork: ""
    property string message: ""
    function invalidateCover() {
        if (!coverRequest || (!coverStale && localArtwork && artwork === requestedArtwork)) return;
        coverStale = true;
        suggestions = [];
        message = "앨범 표지가 바뀌었거나 숨겨졌습니다. 다시 추천받으세요.";
    }
    onArtworkChanged: invalidateCover()
    onLocalArtworkChanged: invalidateCover()
    function applySuggestion() {
        if (!suggestion || (coverRequest && coverStale)) return false;
        if (!theme.setOptions({colorMode: "custom", customAccent: suggestion.accent,
                customTint: suggestion.tint})) {
            message = "색을 저장하지 못했습니다. 설정 상태를 확인하세요.";
            return false;
        }
        message = "색상 변경을 요청했습니다.";
        return true;
    }
    function request(cover) {
        if (reader.running || (cover && !localArtwork)) return;
        suggestions = [];
        selectedIndex = 0;
        coverRequest = cover;
        coverStale = false;
        requestedArtwork = cover ? artwork : "";
        message = "이미지 색을 읽는 중…";
        const args = ["python3", "-B", Quickshell.shellPath("session_extras.py"), cover ? "palette-file" : "palette-pick"];
        if (cover) args.push(requestedArtwork);
        if (!reader.start(args)) message = "이미지 색 추천을 시작할 수 없습니다.";
    }
    BridgeProcess {
        id: reader
        objectName: "paletteReader"
        timeoutMs: 110000
        onFinished: result => {
            if (picker.coverRequest && (picker.coverStale || !picker.localArtwork || picker.artwork !== picker.requestedArtwork)) {
                picker.coverStale = true;
                picker.suggestions = [];
                picker.message = "앨범 표지가 바뀌었거나 숨겨졌습니다. 다시 추천받으세요.";
                return;
            }
            picker.selectedIndex = 0;
            picker.suggestions = result && result.ok ? Logic.paletteOptions(result.value) : [];
            picker.message = picker.suggestion ? (result.value.method === "hct" ? "HCT 추천 색을 선택한 뒤 적용하세요." : "추천 색을 선택한 뒤 적용하세요.") : "이미지를 읽지 못했거나 취소했습니다. XDG Portal 또는 Zenity(Plasma는 KDialog)와 Python Pillow를 확인하세요.";
        }
    }
    TouchButton {
        objectName: "imagePalettePick"
        theme: picker.theme
        Layout.fillWidth: true
        text: "사진에서 색 추천"
        enabled: !reader.running
        onClicked: picker.request(false)
    }
    TouchButton {
        theme: picker.theme
        Layout.fillWidth: true
        visible: picker.localArtwork
        enabled: !reader.running
        text: "앨범 표지에서 색 추천"
        onClicked: picker.request(true)
    }
    ToolLabel {
        theme: picker.theme
        Layout.fillWidth: true
        text: picker.message
        visible: text !== ""
        wrapMode: Text.Wrap
    }
    Flow {
        Layout.fillWidth: true
        visible: picker.suggestions.length > 1
        spacing: 4
        Repeater {
            model: picker.suggestions
            TouchButton {
                required property int index
                required property var modelData
                theme: picker.theme
                text: "추천 " + (index + 1)
                label: text + " " + modelData.accent + " " + modelData.tint
                accent: picker.selectedIndex === index
                Accessible.checkable: true
                Accessible.checked: accent
                onClicked: picker.selectedIndex = index
            }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: !!picker.suggestion
        Rectangle {
            width: 30; height: 30; radius: 10
            color: picker.suggestion ? picker.suggestion.accent : "transparent"
            border.color: picker.theme.stroke
        }
        Rectangle {
            width: 30; height: 30; radius: 10
            color: picker.suggestion ? picker.suggestion.tint : "transparent"
            border.color: picker.theme.stroke
        }
        TouchButton {
            theme: picker.theme
            Layout.fillWidth: true
            enabled: !!picker.suggestion
            text: "추천 색 적용"
            onClicked: picker.applySuggestion()
        }
    }
}
