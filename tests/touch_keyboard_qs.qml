// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "standalone" as Standalone

// Run with the shipped standalone/ directory under Quickshell's config root.
// Keep wanted false: exercise failure handling without a helper or key input.
ShellRoot {
    id: root
    Standalone.TouchKeyboardState { id: keys }

    function check() {
        if (!keys.completed || keys.wanted || keys.phase !== "idle" || keys.request("show") !== "unavailable")
            throw new Error("unexpected keyboard startup");
        for (let attempt = 1; attempt <= 3; ++attempt) {
            keys.shown = true;
            keys.failed(false);
            if (keys.phase !== "starting" || keys.attempt !== attempt || keys.shown)
                throw new Error("transient failure " + attempt);
        }
        keys.failed(false);
        if (keys.phase !== "unavailable" || keys.attempt !== 3)
            throw new Error("did not stop after the last retry");
        keys.retire();
        keys.shown = true;
        keys.failed(true);
        if (keys.phase !== "unavailable" || keys.attempt !== 0 || keys.shown)
            throw new Error("terminal failure scheduled a retry or left the keyboard open");
        keys.retire();
        if (keys.phase !== "idle" || keys.wanted || keys.presented)
            throw new Error("keyboard did not retire");
    }

    Component.onCompleted: Qt.callLater(() => {
        try {
            root.check();
            console.log("MARSHMALLOW_KEYBOARD_QS_PASS");
        } catch (error) {
            console.error("MARSHMALLOW_KEYBOARD_QS_FAIL", error);
        }
        Qt.quit();
    })
}
