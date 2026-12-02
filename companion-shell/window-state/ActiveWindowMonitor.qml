// SPDX-License-Identifier: Apache-2.0
pragma Singleton
import QtQml
import org.kde.taskmanager as TaskManager

// One Plasma task model serves every output. It reads the active window's state and screen
// geometry, and the application IDs of open windows for the dock. Captions are never read.
QtObject {
    id: monitor

    property rect activeScreen: Qt.rect(0, 0, 0, 0)
    property bool expanded: false
    property bool fullscreen: false
    property var appIds: []
    property string activeAppId: ""

    readonly property TaskManager.TasksModel tasks: TaskManager.TasksModel {
        groupMode: TaskManager.TasksModel.GroupDisabled
        sortMode: TaskManager.TasksModel.SortDisabled
        launcherList: []
        onActiveTaskChanged: monitor.refresh()
        onCountChanged: { monitor.refresh(); monitor.refreshApps() }
        onRowsInserted: monitor.refreshApps()
        onRowsRemoved: monitor.refreshApps()
        onDataChanged: function(first, last, roles) {
            // Wayland may report a window before its desktop/app identity is known.
            // An identity update on an inactive row must also update the dock; it
            // does not change the task count or necessarily activate the window.
            const identityChanged = !roles.length || roles.indexOf(TaskManager.AbstractTasksModel.AppId) !== -1
            if (identityChanged)
                monitor.refreshApps()
            const index = activeTask
            if (!index.valid || index.row < first.row || index.row > last.row)
                return
            if (identityChanged || roles.indexOf(TaskManager.AbstractTasksModel.IsActive) !== -1 ||
                    roles.indexOf(TaskManager.AbstractTasksModel.IsFullScreen) !== -1 ||
                    roles.indexOf(TaskManager.AbstractTasksModel.IsMaximized) !== -1 ||
                    roles.indexOf(TaskManager.AbstractTasksModel.IsMinimized) !== -1 ||
                    roles.indexOf(TaskManager.AbstractTasksModel.ScreenGeometry) !== -1)
                monitor.refresh()
        }
        onModelReset: { monitor.refresh(); monitor.refreshApps() }
    }

    function refresh() {
        if (!tasks || !tasks.activeTask.valid) {
            expanded = false
            fullscreen = false
            activeScreen = Qt.rect(0, 0, 0, 0)
            activeAppId = ""
            return
        }
        const index = tasks.activeTask
        const role = TaskManager.AbstractTasksModel
        const bounds = tasks.data(index, role.ScreenGeometry)
        const full = tasks.data(index, role.IsFullScreen)
        const isLarge = full || tasks.data(index, role.IsMaximized)
        activeScreen = bounds && bounds.width > 0 && bounds.height > 0 ? bounds : Qt.rect(0, 0, 0, 0)
        expanded = Boolean(isLarge && tasks.data(index, role.IsActive) && !tasks.data(index, role.IsMinimized))
        fullscreen = Boolean(expanded && full)
        activeAppId = String(tasks.data(index, role.AppId) || "").replace(/\.desktop$/, "").toLowerCase()
    }

    function appIdAt(row) {
        const value = tasks.data(tasks.makeModelIndex(row), TaskManager.AbstractTasksModel.AppId)
        return String(value || "").replace(/\.desktop$/, "").toLowerCase()
    }

    function refreshApps() {
        const ids = []
        for (let row = 0; row < tasks.count; ++row) {
            const id = appIdAt(row)
            if (id && ids.indexOf(id) === -1)
                ids.push(id)
        }
        if (ids.join("\n") !== appIds.join("\n"))
            appIds = ids
    }

    // Bring the first window of an application to the front. False when it has none.
    function activateApp(id) {
        const wanted = String(id || "").toLowerCase()
        for (let row = 0; row < tasks.count; ++row) {
            if (appIdAt(row) === wanted) {
                tasks.requestActivate(tasks.makeModelIndex(row))
                return true
            }
        }
        return false
    }

    Component.onCompleted: { refresh(); refreshApps() }
}
