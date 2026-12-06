// SPDX-License-Identifier: MIT
import QtQuick

// Test-only stand-in for the optional Quickshell SystemTray service.
// The actual production TrayDrawer and Loader lifecycle are exercised.
Item {
    required property var theme
    property var panelWindow: null
    implicitWidth: 320
    implicitHeight: 120
}
