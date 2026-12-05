// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell.Wayland

// Loaded only when the independent registry feed advertises idle-inhibit.
// No focus, new window, privileged input capture or global compositor setting.
IdleInhibitor {
    window: null
    enabled: false
}
