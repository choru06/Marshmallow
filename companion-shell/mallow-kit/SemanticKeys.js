// SPDX-License-Identifier: MIT
.pragma library

function activation(event) {
    return (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Select)
        && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier;
}

// Consume recognized repeats even if focus changed after the original press.
// Keep modified shortcuts, Space and native directional repeat untouched.
function press(event, enabled, execute) {
    if (!activation(event)) return false;
    event.accepted = true;
    if (enabled && !event.isAutoRepeat) execute();
    return true;
}

function release(event) {
    if (!activation(event)) return false;
    event.accepted = true;
    return true;
}

// Enter belongs to TextInput/IME (including validator and accepted signal).
// Select is an explicit controller activation only outside composition.
function searchPress(event, composing, execute) {
    if (composing || !activation(event)) return false;
    if (event.isAutoRepeat) {
        event.accepted = true;
        return true;
    }
    if (event.key !== Qt.Key_Select) return false;
    return press(event, true, execute);
}

// AbstractButton's native platform ButtonPressKeys ignore modifiers. Once
// Qt shortcut routing has delivered an event to this button, prevent an
// ineligible semantic key from falling through to native activation.
// TextInput and generic non-button callers retain press/release unchanged.
function buttonGuard(event) {
    if (event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter && event.key !== Qt.Key_Select) return false;
    event.accepted = true;
    return true;
}
function buttonPress(event, enabled, execute) {
    return press(event,enabled,execute) || buttonGuard(event);
}
function buttonRelease(event) {
    return release(event) || buttonGuard(event);
}
