// SPDX-License-Identifier: MIT
pragma Singleton
import QtQml
import Quickshell
import "../LauncherLogic.js" as Logic

QtObject {
    // The drawer is destroyed when its sheet closes, but this per-engine
    // singleton survives. The binding retains DesktopEntries and metadata
    // dependencies, so changes rebuild both the index and its query cache.
    readonly property var index: Logic.buildIndex(Array.from(DesktopEntries.applications.values))
    readonly property var ranker: Logic.createRanker(index)
    readonly property var access: Logic.createCatalogAccess(index)
}
