// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick

// The compositor can offer or withdraw the existing managed-session
// confirmation. It never tells the shell that the user accepted it.
QtObject {
    id: shortcut
    required property string display
    required property string endpoint
    required property bool allowed
    readonly property string sessionTag: {
        const match = endpoint.match(/^\/.*\/(mm-session-[A-Za-z0-9_-]+)\/control$/);
        return match ? match[1] : "";
    }
    readonly property bool available: allowed && display !== "" && sessionTag !== ""
    property double lastSeen: 0
    property double serial: 0
    property QtObject owner: null
    property Item panel: null
    property bool openedSheet: false
    function current() {
        return owner?.page === "controls" ? owner.sheetItem?.sessionControls : null;
    }
    readonly property string status: !available ? "unavailable" : panel?.logoutConfirmation
        ? panel.logoutFocus : "closed"
    onAvailableChanged: if (!available) dismiss()
    onOwnerChanged: if (!owner) dismiss()
    readonly property Connections pageObserver: Connections {
        target: shortcut.owner
        function onPageChanged() {
            if (shortcut.owner?.page !== "controls") shortcut.dismiss();
        }
        function onSheetItemChanged() {
            if (shortcut.panel && shortcut.current() !== shortcut.panel) shortcut.dismiss();
        }
    }
    readonly property Connections observer: Connections {
        target: shortcut.panel
        function onLogoutConfirmationChanged() {
            if (!shortcut.panel?.logoutConfirmation) shortcut.dismiss();
        }
    }

    function matches(output, tag, value) {
        const id = Number(value);
        return output === display && display !== "" && tag === sessionTag && tag !== ""
            && Number.isSafeInteger(id) && id > 0 && String(id) === value;
    }
    function request(scene, output, tag, value) {
        if (!matches(output, tag, value) || Number(value) <= lastSeen) return false;
        // A replay cannot open or extend a prompt, even after it was refused.
        lastSeen = Number(value);
        if (!available || serial || !scene || scene.sheetOperationBusy || scene.switcherShown
                || (scene.page !== "" && scene.page !== "controls")) return false;
        const id = lastSeen;
        serial = id;
        openedSheet = scene.page === "";
        owner = scene;
        if (openedSheet && !scene.openPage("controls")) {
            dismiss();
            return false;
        }
        // The overlay's synchronous Loader may not have observed page yet.
        // Give it one event-loop turn, never a queue behind unrelated work.
        if (!current()) {
            Qt.callLater(() => shortcut.present(id));
            return true;
        }
        return present(id);
    }
    function present(id) {
        if (serial !== id) return false;
        const controls = current();
        if (!available || !controls || !controls.visible || !controls.enabled || controls.confirming
                || !controls.standaloneVisible || !controls.sessionActions.includes("logout")) {
            dismiss();
            return false;
        }
        controls.openSessionConfirmation("logout", true, null);
        if (serial !== id || !available || controls !== current() || !controls.logoutConfirmation) {
            if (controls.logoutConfirmation) controls.closeSessionConfirmation(false);
            if (serial === id) dismiss();
            return false;
        }
        panel = controls;
        return true;
    }
    function cancel(output, tag, value) {
        if (!matches(output, tag, value)) return false;
        // Independent IPC helpers may finish out of order.
        lastSeen = Math.max(lastSeen, Number(value));
        // A newer physical press needn't replace an already visible offer.
        // Its focus-loss or lock cancellation must still retire that offer.
        if (!serial || Number(value) < serial) return false;
        dismiss();
        return true;
    }
    function dismiss() {
        if (!serial) return;
        const scene = owner;
        const controls = panel;
        const close = openedSheet && !!scene && scene.page === "controls" && current() === controls;
        serial = 0;
        panel = null;
        owner = null;
        if (controls?.logoutConfirmation) controls.closeSessionConfirmation(false);
        // Controls closes its bar *before* dispatching an explicit choice.
        // Wait for that stack to unwind: hiding the sheet synchronously may
        // destroy its Loader and prevent the accepted request from running.
        if (close) Qt.callLater(() => {
            if (!shortcut.serial && scene?.page === "controls"
                    && scene.sheetItem?.sessionControls === controls && !controls?.confirming)
                scene.closeSheet();
        });
    }
}
