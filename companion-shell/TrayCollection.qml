// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Services.SystemTray

TrayCollectionContent {
    entries: SystemTray.items.values
    passiveStatus: Status.Passive
    attentionStatus: Status.NeedsAttention
}
