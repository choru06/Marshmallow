// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import "SemanticKeys.js" as Activation

// Common MallowKit behavior. Consumers own paint, size and accessible names;
// Qt retains pointer, Space, shortcut and focus traversal ownership.
Button {
    id: control
    focusPolicy: Qt.StrongFocus

    function handleActivationKey(event) {
        return Activation.buttonPress(event, control.enabled, () => control.click());
    }
    Keys.onPressed: event => control.handleActivationKey(event)
    Keys.onReleased: event => Activation.buttonRelease(event)
}
