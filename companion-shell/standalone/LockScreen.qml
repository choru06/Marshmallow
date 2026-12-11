// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Services.Pam
import "StandaloneLogic.js" as Logic

// The Marshmallow lock screen for the standalone session (ext-session-lock-v1).
// shell.qml loads this file through a Loader: if Quickshell.Wayland's session
// lock or Quickshell.Services.Pam is missing, loading fails, the lock reports
// "unavailable" and LockRouter keeps the swaylock path.
//
// Security model (see docs/STANDALONE.ko.md "마시멜로 잠금 화면"):
//   - The session counts as locked only after the compositor confirms the lock
//     (WlSessionLock.secure).
//   - Only PAM success, or logind's Unlock for this session, unlocks.
//   - With ext-session-lock the compositor, not this client, keeps the screen
//     locked: if this process crashes or a QML error breaks the surface, the
//     outputs stay locked (blank) until a locker unlocks them. Quickshell also
//     keeps the lock if this object is destroyed without unlocking.
Scope {
    id: root
    required property var theme
    property var weather: null

    // Probed once at start; never changed by a failed lock attempt.
    property bool probed: false
    property bool sessionLockSupported: false
    property string pamService: ""
    readonly property bool available: probed && sessionLockSupported && pamService !== ""
    readonly property string unavailableReason: !probed ? "확인하는 중입니다."
        : !sessionLockSupported ? "이 컴포지터는 잠금 프로토콜(ext-session-lock-v1)을 지원하지 않습니다."
        : pamService === "" ? "사용할 수 있는 PAM 설정(/etc/pam.d/swaylock 또는 login)을 찾지 못했습니다." : ""
    readonly property alias controller: control
    readonly property string state: control.state

    function lock() { return available && control.lock(); }
    function sessionUnlockRequested() { return control.sessionUnlockRequested(); }

    Process {
        id: probe
        readonly property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
        command: daemon ? [daemon, "--lock-capability"]
            : ["python3", "-B", Quickshell.shellPath("standalone/lock_capability.py")]
        running: true
        stdout: StdioCollector {
            onStreamFinished: {
                let report = null;
                try { report = JSON.parse(text); } catch (_) { report = null; }
                if (report && typeof report === "object") {
                    root.sessionLockSupported = report.sessionLock === true;
                    root.pamService = Logic.lockPamService([report.pamService]);
                }
                root.probed = true;
            }
        }
        onExited: root.probed = true
    }

    WlSessionLock {
        id: compositorLock
        WlSessionLockSurface {
            id: lockSurface
            color: root.theme.paper
            LockSurface {
                anchors.fill: parent
                theme: root.theme
                weather: root.weather
                controller: control
                userName: Quickshell.env("USER") || ""
            }
        }
    }

    PamContext {
        id: pamContext
        // A file in the system's own /etc/pam.d, as swaylock uses. The repo
        // ships no PAM policy, and nothing here writes to /etc.
        configDirectory: "/etc/pam.d"
        config: root.pamService || "login"
        onPamMessage: control.pamMessage()
        onCompleted: result => control.pamCompleted(
            result === PamResult.Success ? "success" : result === PamResult.Failed ? "failed"
            : result === PamResult.MaxTries ? "maxTries" : "error")
        onError: error => control.pamError(
            error === PamError.StartFailed ? "startFailed" : error === PamError.TryAuthFailed ? "tryAuthFailed" : "internal")
    }

    LockScreenController {
        id: control
        sessionLock: compositorLock
        pam: pamContext
    }
}
