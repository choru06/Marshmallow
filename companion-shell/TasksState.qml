import QtQuick

// Task contents are private Config data, never part of an appearance profile.
// Every operation starts from the latest queued snapshot so screens and rapid
// edits share one list without replacing each other's changes.
QtObject {
    id: tasks
    required property var theme
    property int nextSequence: 0
    property string message: ""
    readonly property int limit: 100
    readonly property int textLimit: 160
    readonly property var items: currentItems()
    readonly property var savedItems: Array.isArray(theme.tasks) ? theme.tasks : []
    readonly property bool showCompleted: theme.editingOptions ? theme.editingOptions.tasksShowCompleted !== false : theme.tasksShowCompleted !== false
    readonly property var visibleItems: showCompleted ? items : items.filter(item => !item.done)
    readonly property int remainingCount: items.filter(item => !item.done).length
    readonly property int completedCount: items.length - remainingCount
    readonly property bool saving: theme.optionsSaving === true
    readonly property bool writable: theme.settingsWritable !== false

    function currentItems() {
        const options = typeof theme.currentOptions === "function" ? theme.currentOptions() : theme;
        return Array.isArray(options.tasks) ? options.tasks : [];
    }
    function save(items) {
        if (!writable) { message = "현재 설정 파일에는 할 일을 저장할 수 없습니다."; return false; }
        const accepted = theme.setOption("tasks", items);
        if (!accepted) { message = theme.settingsMessage || "할 일을 저장하지 못했습니다."; return false; }
        message = "";
        return true;
    }
    function add(text) {
        text = typeof text === "string" ? text.trim() : "";
        if (!text) { message = "할 일을 입력해 주세요."; return ""; }
        if (text.length > textLimit) { message = "할 일은 160자까지 적을 수 있습니다."; return ""; }
        const values = currentItems();
        if (values.length >= limit) { message = "할 일은 100개까지 보관할 수 있습니다. 필요 없는 항목을 삭제해 주세요."; return ""; }
        let id;
        do {
            nextSequence += 1;
            id = "task-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 9) + "-" + nextSequence.toString(36);
        } while (values.some(item => item.id === id));
        return save(values.concat([{id: id, text: text, done: false}])) ? id : "";
    }
    function toggle(id) {
        const values = currentItems();
        if (!values.some(item => item.id === id)) return false;
        return save(values.map(item => item.id === id ? {id: item.id, text: item.text, done: !item.done} : item));
    }
    function remove(id) {
        const values = currentItems();
        if (!values.some(item => item.id === id)) return false;
        return save(values.filter(item => item.id !== id));
    }
}
