// SPDX-License-Identifier: Apache-2.0
pragma Singleton
import QtQml
import org.kde.taskmanager as TaskManager

// One Plasma task model serves every output. Only active-window state and screen geometry are read.
QtObject {
    id: monitor

    property rect activeScreen: Qt.rect(0, 0, 0, 0)
    property bool expanded: false
    property bool fullscreen: false

    readonly property TaskManager.TasksModel tasks: TaskManager.TasksModel {
        groupMode: TaskManager.TasksModel.GroupDisabled
        sortMode: TaskManager.TasksModel.SortDisabled
        launcherList: []
        onActiveTaskChanged: monitor.refresh()
        onCountChanged: monitor.refresh()
        onDataChanged: function(first, last, roles) {
            const index = activeTask
            if (!index.valid || index.row < first.row || index.row > last.row)
                return
            if (!roles.length || roles.indexOf(TaskManager.AbstractTasksModel.IsActive) !== -1 ||
                    roles.indexOf(TaskManager.AbstractTasksModel.IsFullScreen) !== -1 ||
                    roles.indexOf(TaskManager.AbstractTasksModel.IsMaximized) !== -1 ||
                    roles.indexOf(TaskManager.AbstractTasksModel.IsMinimized) !== -1 ||
                    roles.indexOf(TaskManager.AbstractTasksModel.ScreenGeometry) !== -1)
                monitor.refresh()
        }
        onModelReset: monitor.refresh()
    }

    function refresh() {
        if (!tasks || !tasks.activeTask.valid) {
            expanded = false
            fullscreen = false
            activeScreen = Qt.rect(0, 0, 0, 0)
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
    }

    Component.onCompleted: refresh()
}
