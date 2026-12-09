import QtQuick
import QtQuick.Controls

TextArea {
    id: control
    required property var theme
    color: enabled ? theme.ink : theme.muted
    placeholderTextColor: theme.muted
    // Use the same contrast-checked selection pair as the window palette.
    selectionColor: theme.accent
    selectedTextColor: theme.onAccent
    font.pixelSize: theme.body
    // The containing ScrollView owns a vertical reading viewport. A long
    // file name or URL must not extend beyond it and lose its suffix.
    wrapMode: TextEdit.WrapAtWordBoundaryOrAnywhere
    textFormat: TextEdit.PlainText
    selectByMouse: true
    padding: 12
    background: MallowInputWell {
        theme: control.theme
        focused: control.activeFocus
        interactive: control.enabled && !control.readOnly
    }
}
