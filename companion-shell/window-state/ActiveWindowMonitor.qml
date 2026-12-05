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
    // Open windows per application ID, for the dock's one or two dots.
    property var appCounts: ({})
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
        const counts = {}
        for (let row = 0; row < tasks.count; ++row) {
            const id = appIdAt(row)
            if (!id)
                continue
            if (ids.indexOf(id) === -1)
                ids.push(id)
            counts[id] = (counts[id] || 0) + 1
        }
        if (ids.join("\n") !== appIds.join("\n"))
            appIds = ids
        if (JSON.stringify(counts) !== JSON.stringify(appCounts))
            appCounts = counts
    }

    function validRect(rect) {
        return !!rect && rect.width > 0 && rect.height > 0
    }

    // Whether a task's window is on the output with these bounds.
    function rowOnScreen(row, rect) {
        const bounds = tasks.data(tasks.makeModelIndex(row), TaskManager.AbstractTasksModel.ScreenGeometry)
        if (!validRect(bounds))
            return false
        const x = bounds.x + bounds.width / 2, y = bounds.y + bounds.height / 2
        return x >= rect.x && x < rect.x + rect.width && y >= rect.y && y < rect.y + rect.height
    }

    // Task rows of one application; those on the given output first when it has any.
    function rowsFor(id, screenRect) {
        const wanted = String(id || "").replace(/\.desktop$/, "").toLowerCase()
        const rows = []
        if (!wanted)
            return rows
        for (let row = 0; row < tasks.count; ++row) {
            if (appIdAt(row) === wanted)
                rows.push(row)
        }
        if (validRect(screenRect)) {
            const local = rows.filter(row => rowOnScreen(row, screenRect))
            if (local.length > 0)
                return local
        }
        return rows
    }

    // Plasma's native geometry hint. The QRect is in screen coordinates
    // (X11); Wayland maps the QQuickItem to its surface and uses the delegate
    // itself. Do not invent a window rectangle or affect another output.
    // API: https://api.kde.org/legacy/plasma/plasma-workspace/html/classTaskManager_1_1TasksModel.html
    function publishAppAnchor(id, screenRect, delegate) {
        if (!validRect(screenRect) || ![screenRect.x,screenRect.y,screenRect.width,screenRect.height].every(Number.isFinite)
                || !delegate || !delegate.visible || !Number.isFinite(delegate.width)
                || !Number.isFinite(delegate.height) || delegate.width <= 0 || delegate.height <= 0
                || typeof delegate.mapToGlobal !== "function"
                || typeof tasks.requestPublishDelegateGeometry !== "function") return false;
        const local = rowsFor(id).filter(row => rowOnScreen(row, screenRect));
        if (local.length === 0) return false;
        const a = delegate.mapToGlobal(0,0);
        const b = delegate.mapToGlobal(delegate.width,delegate.height);
        if (![a.x,a.y,b.x,b.y].every(Number.isFinite)) return false;
        const x = Math.floor(Math.min(a.x,b.x)), y = Math.floor(Math.min(a.y,b.y));
        const width = Math.ceil(Math.max(a.x,b.x))-x, height = Math.ceil(Math.max(a.y,b.y))-y;
        if (width <= 0 || height <= 0 || width > screenRect.width || height > screenRect.height) return false;
        const geometry = Qt.rect(x,y,width,height);
        // Older / alternate platform backends can omit or reject this
        // optional hint. Activation must still run normally in that case.
        try {
            for (const row of local)
                tasks.requestPublishDelegateGeometry(tasks.makeModelIndex(row), geometry, delegate);
        } catch (_) { return false; }
        return true;
    }

    // A dock tap on an application: activateApp(id[, screenRect]). False when it has no window.
    // - Its only window is in front: minimize it.
    // - One of several windows is in front: bring the next one forward.
    // - Otherwise: bring its first window (on screenRect when given) forward.
    // The output is an optional second argument, so callers through the
    // meta-object (and older ones) still call it with the ID alone.
    function activateApp(id) {
        const screenRect = arguments.length > 1 ? arguments[1] : null
        const rows = rowsFor(id, screenRect)
        if (rows.length === 0)
            return false
        const role = TaskManager.AbstractTasksModel
        const current = rows.findIndex(row => tasks.data(tasks.makeModelIndex(row), role.IsActive) === true)
        if (current >= 0 && rows.length >= 2) {
            tasks.requestActivate(tasks.makeModelIndex(rows[(current + 1) % rows.length]))
            return true
        }
        if (current >= 0 && !tasks.data(tasks.makeModelIndex(rows[current]), role.IsMinimized)) {
            tasks.requestToggleMinimized(tasks.makeModelIndex(rows[current]))
            return true
        }
        tasks.requestActivate(tasks.makeModelIndex(rows[0]))
        return true
    }

    // Ask every window of an application to close. Apps may still ask about
    // unsaved work. False when it has no window.
    function closeApp(id) {
        const indexes = rowsFor(id).map(row => tasks.makeModelIndex(row))
        for (const index of indexes)
            tasks.requestClose(index)
        return indexes.length > 0
    }

    Component.onCompleted: { refresh(); refreshApps() }
}
