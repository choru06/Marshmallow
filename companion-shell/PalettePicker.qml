// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "SessionExtrasLogic.js" as Logic
import "PaletteSelection.js" as Selection

ColumnLayout {
    id: picker
    required property var theme
    property string artwork: ""
    // Optional synchronous appearance staging, never a live settings write.
    property var draftApply: null
    readonly property bool localArtwork: theme.mediaArtworkMode !== "off" && /^file:\/\/(?:\/|localhost\/)/i.test(artwork)
    property var suggestions: []
    property int selectedIndex: 0
    readonly property var suggestion: selectedIndex >= 0 && selectedIndex < suggestions.length ? suggestions[selectedIndex] : null
    property var submitted: null
    property var pressedSuggestion: null
    property bool invalidatedPress: false
    property bool requestHidden: false
    readonly property bool saving: submitted !== null
    readonly property var hostWindow: Window.window
    readonly property bool presentationActive: Selection.presented(visible, enabled,
        !hostWindow || (hostWindow.visibility !== Window.Hidden && hostWindow.visibility !== Window.Minimized))
    readonly property bool canApply: presentationActive && !reader.running && !saving
        && (draftApply !== null || (theme.settingsWritable !== false && theme.optionsSaving !== true))
        && !!suggestion && (!coverRequest || !coverStale)
    onSuggestionChanged: if (pressedSuggestion && !Selection.samePair(pressedSuggestion, suggestion)) invalidatedPress = true
    onPresentationActiveChanged: {
        requestHidden = Selection.invalidate(requestHidden, !!reader && reader.running, presentationActive);
        invalidatedPress = Selection.invalidate(invalidatedPress, !!pressedSuggestion, presentationActive);
    }
    onCanApplyChanged: {
        invalidatedPress = Selection.invalidate(invalidatedPress, !!pressedSuggestion, canApply);
    }
    function finishApply(ok) {
        if (!submitted) return;
        submitted = null;
        message = ok ? "추천 색을 저장했습니다." : "추천 색을 저장하지 못했습니다. 다시 시도하세요.";
    }
    Connections {
        target: picker.theme
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) {
            if (!picker.submitted) return;
            if (Selection.matchesSaved(picker.submitted, snapshot)) picker.finishApply(true);
            else if (picker.theme.optionsSaving !== true) picker.finishApply(false);
        }
        function onOptionsSaveFailed() {
            if (picker.submitted) picker.finishApply(false);
        }
    }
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
        if (!canApply) return false;
        const pair = {accent: suggestion.accent, tint: suggestion.tint};
        if (draftApply !== null) {
            const accepted = draftApply({colorMode:"custom",customAccent:pair.accent,customTint:pair.tint});
            message = accepted ? "추천 색을 조합판에 담았습니다." : "조합판에 담지 못했습니다.";
            return accepted === true;
        }
        submitted = pair;
        message = "추천 색 저장 중…";
        if (!theme.setOptions({colorMode: "custom", customAccent: pair.accent,
                customTint: pair.tint})) {
            finishApply(false);
            return false;
        }
        // An identical choice may be accepted without an asynchronous signal.
        if (submitted && theme.optionsSaving !== true)
            finishApply(Selection.matchesSaved(pair, theme));
        return true;
    }
    function request(cover) {
        if (!presentationActive || reader.running || saving || (cover && !localArtwork)) return;
        requestHidden = false;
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
            if (picker.requestHidden || !picker.presentationActive) {
                picker.suggestions = [];
                picker.message = "화면을 벗어나 색 추천을 취소했습니다. 다시 추천받으세요.";
                return;
            }
            if (picker.coverRequest && (picker.coverStale || !picker.localArtwork || picker.artwork !== picker.requestedArtwork)) {
                picker.coverStale = true;
                picker.suggestions = [];
                picker.message = "앨범 표지가 바뀌었거나 숨겨졌습니다. 다시 추천받으세요.";
                return;
            }
            picker.selectedIndex = 0;
            picker.suggestions = result && result.ok ? Logic.paletteOptions(result.value) : [];
            picker.message = picker.suggestion ? (result.value.method === "hct" ? "HCT 추천 색을 선택한 뒤 적용하세요." : "추천 색을 선택한 뒤 적용하세요.") : "이미지를 읽지 못했거나 취소했습니다. XDG Portal 또는 Zenity(Plasma는 KDialog와 Python Pillow)를 확인하세요.";
        }
    }
    TouchButton {
        objectName: "imagePalettePick"
        theme: picker.theme
        Layout.fillWidth: true
        text: "사진에서 색 추천"
        enabled: !reader.running && !picker.saving
        onClicked: picker.request(false)
    }
    TouchButton {
        theme: picker.theme
        Layout.fillWidth: true
        visible: picker.localArtwork
        enabled: !reader.running && !picker.saving
        text: "앨범 표지에서 색 추천"
        onClicked: picker.request(true)
    }
    ToolLabel {
        theme: picker.theme
        Layout.fillWidth: true
        objectName: "paletteSaveStatus"
        text: picker.message
        visible: text !== ""
        Accessible.role: Accessible.StaticText
        wrapMode: Text.Wrap
    }
    // Moves the choice by one with the arrow keys and keeps focus on it, like a radio group.
    function moveSelection(step) {
        if (!presentationActive || saving || reader.running || suggestions.length < 2) return false;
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
                enabled: !picker.saving && !reader.running
                accent: picker.selectedIndex === index
                Accessible.role: Accessible.RadioButton
                Accessible.checkable: true
                Accessible.checked: accent
                onClicked: if (enabled && visible && picker.presentationActive
                    && Selection.samePair(picker.suggestions[index], modelData)) picker.selectedIndex = index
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
            border.color: picker.theme.stroke
            Accessible.role: Accessible.Graphic
            Accessible.name: picker.suggestion ? "강조색 " + picker.suggestion.accent : ""
        }
        Rectangle {
            objectName: "paletteTintSwatch"
            width: 30; height: 30; radius: 10
            color: picker.suggestion ? picker.suggestion.tint : "transparent"
            border.color: picker.theme.stroke
            Accessible.role: Accessible.Graphic
            Accessible.name: picker.suggestion ? "바탕색 " + picker.suggestion.tint : ""
        }
        TouchButton {
            theme: picker.theme
            Layout.fillWidth: true
            objectName: "paletteApply"
            // Keep the focused action in the tab order during its own save;
            // canApply still rejects all repeat activations.
            enabled: picker.canApply || picker.saving
            text: picker.saving ? "추천 색 저장 중…" : "추천 색 적용"
            onPressed: {
                picker.pressedSuggestion = picker.suggestion;
                picker.invalidatedPress = !picker.canApply;
            }
            onCanceled: { picker.pressedSuggestion = null; picker.invalidatedPress = false; }
            onClicked: {
                const valid = Selection.canCommit(picker.pressedSuggestion, picker.suggestion, picker.invalidatedPress);
                picker.pressedSuggestion = null;
                picker.invalidatedPress = false;
                if (valid) picker.applySuggestion();
            }
        }
    }
}
