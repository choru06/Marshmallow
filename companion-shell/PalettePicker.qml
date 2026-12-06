// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "SessionExtrasLogic.js" as Logic

ColumnLayout {
    id: picker
    required property var theme
    MotionStyle {
        id: swatchMotion
        theme: picker.theme
        channel: "controls"
    }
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
    // Moves the choice by one with the arrow keys and keeps focus on it, like a radio group.
    function moveSelection(step) {
        if (suggestions.length < 2) return false;
        selectedIndex = Math.max(0, Math.min(suggestions.length - 1, selectedIndex + step));
        const chip = suggestionChips.itemAt(selectedIndex);
        if (chip) chip.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    Flow {
        objectName: "paletteSuggestions"
        Layout.fillWidth: true
        visible: picker.suggestions.length > 1
        spacing: 4
        Accessible.role: Accessible.Grouping
        Accessible.name: "추천 색 고르기"
        Repeater {
            id: suggestionChips
            model: picker.suggestions
            TouchButton {
                required property int index
                required property var modelData
                objectName: "paletteSuggestion" + index
                theme: picker.theme
                // The check mark keeps the choice readable without telling colours apart.
                text: (accent ? "✓ " : "") + "추천 " + (index + 1)
                label: "추천 " + (index + 1) + ", 강조색 " + modelData.accent + ", 바탕색 " + modelData.tint
                accent: picker.selectedIndex === index
                Accessible.role: Accessible.RadioButton
                Accessible.checkable: true
                Accessible.checked: accent
                onClicked: picker.selectedIndex = index
                Keys.onLeftPressed: event => { event.accepted = picker.moveSelection(LayoutMirroring.enabled ? 1 : -1); }
                Keys.onRightPressed: event => { event.accepted = picker.moveSelection(LayoutMirroring.enabled ? -1 : 1); }
                Keys.onUpPressed: event => { event.accepted = picker.moveSelection(-1); }
                Keys.onDownPressed: event => { event.accepted = picker.moveSelection(1); }
            }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: !!picker.suggestion
        Rectangle {
            objectName: "paletteAccentSwatch"
            width: 30; height: 30; radius: 10
            color: picker.suggestion ? picker.suggestion.accent : "transparent"
            Behavior on color {
                enabled: picker.visible && swatchMotion.fade
                ColorAnimation { duration: swatchMotion.duration("fade") }
            }
            border.color: picker.theme.stroke
            Accessible.role: Accessible.Graphic
            Accessible.name: picker.suggestion ? "강조색 " + picker.suggestion.accent : ""
        }
        Rectangle {
            objectName: "paletteTintSwatch"
            width: 30; height: 30; radius: 10
            color: picker.suggestion ? picker.suggestion.tint : "transparent"
            Behavior on color {
                enabled: picker.visible && swatchMotion.fade
                ColorAnimation { duration: swatchMotion.duration("fade") }
            }
            border.color: picker.theme.stroke
            Accessible.role: Accessible.Graphic
            Accessible.name: picker.suggestion ? "바탕색 " + picker.suggestion.tint : ""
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
