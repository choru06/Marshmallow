// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell.Wayland

// Loaded dynamically: older Quickshell builds without IdleMonitor must still
// be able to load the desktop and show the unsupported state.
IdleMonitor {
    enabled: false
    respectInhibitors: true
    timeout: 300
}
