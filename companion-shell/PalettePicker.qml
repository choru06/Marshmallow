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
    property var suggestion: null
    property string message: ""
    function request(cover) {
        if (reader.running || (cover && !localArtwork)) return;
        suggestion = null;
        message = "이미지 색을 읽는 중…";
        const args = ["python3", Quickshell.shellPath("session_extras.py"), cover ? "palette-file" : "palette-pick"];
        if (cover) args.push(artwork);
        reader.start(args);
    }
    BridgeProcess {
        id: reader
        timeoutMs: 110000
        onFinished: result => {
            picker.suggestion = result && result.ok && Logic.validPalette(result.value) ? result.value : null;
            picker.message = picker.suggestion ? "색을 확인한 뒤 적용하세요." : "이미지를 읽지 못했거나 취소했습니다. kdialog 및 Python Pillow 지원을 확인하세요.";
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
            onClicked: if (picker.suggestion) {
                picker.theme.setOptions({colorMode: "custom", customAccent: picker.suggestion.accent,
                    customTint: picker.suggestion.tint});
            }
        }
    }
}
