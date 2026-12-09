.pragma library

function returnKey(event) {
    return (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Select)
        && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier;
}

// Match shell TouchButton. Space and navigation remain native Qt behavior.
function activate(control, event) {
    if (!returnKey(event)) return;
    event.accepted = true;
    if (!event.isAutoRepeat && control.enabled) control.click();
}
function release(event) {
    if (returnKey(event)) event.accepted = true;
}
