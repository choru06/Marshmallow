// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell

// Stage only the test helper as remote.py; never point this at a real client.
ShellRoot {
    id: root
    property int sessions: 0
    property int runningEvents: 0
    property int finishedEvents: 0
    property bool failed: false

    function fail(reason) {
        failed = true;
        console.error("MARSHMALLOW_REMOTE_QS_FAIL", reason);
        Qt.quit();
    }

    function afterProbe() {
        if (failed) return;
        if (!remote.probedOnce || !remote.available || remote.probeError || remote.active
                || runningEvents !== sessions || finishedEvents !== sessions)
            return fail("unexpected state after probe");
        if (sessions === 2) {
            console.log("MARSHMALLOW_REMOTE_QS_PASS");
            Qt.quit();
            return;
        }
        const index = ++sessions;
        const profile = {server: "fixture-" + index + ".invalid", fullscreen: false};
        const value = index === 1 ? '한글 "$HOME"\n값' : "";
        try {
            if (!remote.connect(profile, value, false) || remote.phase !== "connecting" || remote.errorMessage
                    || remote.connect(profile, "", false))
                fail("launch or overlap check failed");
        } catch (_) {
            fail("launch threw");
        }
    }

    RemoteState {
        id: remote
        preloadProbe: false
        onLoadingChanged: if (!loading) Qt.callLater(root.afterProbe)
        onClientRunningChanged: if (clientRunning) ++root.runningEvents
        onNotified: message => {
            const failure = root.sessions === 1;
            const expected = failure ? "local-failure" : "local-success";
            if (active || message !== expected || errorMessage !== (failure ? expected : "")
                    || statusText !== (failure ? "" : expected))
                return root.fail("unexpected terminal result");
            ++root.finishedEvents;
        }
    }

    Component.onCompleted: Qt.callLater(() => {
        if (remote.helper !== Quickshell.env("MM_REMOTE_QS_FIXTURE") || !remote.refresh())
            root.fail("fixture unavailable");
    })
}
