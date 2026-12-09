import QtQuick
import "TasksLogic.js" as Logic
import "SettingsSchema.js" as Schema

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
    // A task edit was accepted and its write has not finished yet. Only then
    // is a failed save this list's business (other pages' messages are not).
    property bool awaitingSave: false
    property Connections saves: Connections {
        target: tasks.theme
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) { if (tasks.theme.optionsSaving !== true) tasks.awaitingSave = false; }
        function onOptionsSaveFailed() {
            if (!tasks.awaitingSave) return;
            tasks.awaitingSave = false;
            tasks.message = "할 일을 저장하지 못했습니다. 저장 공간과 설정 폴더의 쓰기 권한을 확인하세요.";
        }
    }

    function currentItems() {
        // editingOptions is Config's newest request, read without a copy.
        const options = theme.editingOptions && typeof theme.editingOptions === "object" ? theme.editingOptions : theme;
        return Array.isArray(options.tasks) ? options.tasks : [];
    }
    function save(items) {
        if (!writable) { message = "현재 설정 파일에는 할 일을 저장할 수 없습니다."; return false; }
        const accepted = theme.setOption("tasks", items);
        if (!accepted) { message = "할 일을 저장하지 못했습니다."; return false; }
        message = "";
        awaitingSave = theme.optionsSaving === true;
        return true;
    }
    function validateText(text) {
        if (typeof text !== "string" || !text.trim()) {
            message = "할 일을 입력해 주세요.";
            return false;
        }
        if (text.length > textLimit) {
            message = "할 일은 160자까지 적을 수 있습니다. 글자를 줄인 뒤 저장하세요.";
            return false;
        }
        // Interactive writes must never acknowledge a repaired/truncated
        // draft. Leave it in the editor for the user to correct explicitly.
        if (Schema.taskText(text) !== text.trim()) {
            message = "완전하지 않은 문자가 있습니다. 입력을 확인한 뒤 다시 저장하세요.";
            return false;
        }
        return true;
    }
    function add(text) {
        if (!validateText(text)) return "";
        text = text.trim();
        const values = currentItems();
        if (values.length >= limit) { message = "할 일은 100개까지 보관할 수 있습니다. 필요 없는 항목을 삭제해 주세요."; return ""; }
        let id;
        do {
            nextSequence += 1;
            id = "task-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 9) + "-" + nextSequence.toString(36);
        } while (values.some(item => item.id === id));
        return save(values.concat([{id: id, text: text, done: false}])) ? id : "";
    }
    // Compare only the original text: a concurrent completion is independent
    // and must survive an edit. Never recreate a deleted task or overwrite a
    // different title that another screen already submitted.
    function rename(id, originalText, text) {
        if (!writable) { message = "현재 설정 파일에는 할 일을 저장할 수 없습니다."; return false; }
        if (!validateText(text)) return false;
        text = text.trim();
        const values = currentItems();
        const item = values.find(value => value.id === id);
        if (!item || item.text !== originalText) {
            message = "다른 화면에서 할 일이 바뀌었습니다. 초안을 복사한 뒤 취소하고 다시 수정하세요.";
            return false;
        }
        if (item.text === text) { message = ""; return true; }
        return save(values.map(value => value.id === id ? {id: value.id, text: text, done: value.done} : value));
    }
    function moveTask(id, direction, neighborId) {
        if (!writable) { message = "현재 설정 파일에는 할 일을 저장할 수 없습니다."; return false; }
        const reordered = Logic.moveTask(currentItems(), id, direction, neighborId);
        if (!reordered) {
            message = "할 일 순서가 바뀌었습니다. 다시 확인하세요.";
            return false;
        }
        return save(reordered);
    }
    function toggle(id, expected) {
        const values = currentItems();
        if (!Logic.taskActionItem(values, id, expected, "toggle")) {
            message = "할 일이 바뀌었습니다. 다시 확인하세요.";
            return false;
        }
        return save(values.map(item => item.id === id ? {id: item.id, text: item.text, done: !item.done} : item));
    }
    // Undo a deletion: put the same task back where it was, unless it already
    // came back (another screen) or the list is full.
    function restore(item, index, beforeId, afterId) {
        if (!item || typeof item.id !== "string" || !validateText(item.text)) return false;
        const values = currentItems();
        if (values.some(value => value.id === item.id)) return false;
        if (values.length >= limit) { message = "할 일은 100개까지 보관할 수 있습니다."; return false; }
        const at = Logic.restoreIndex(values, {index, beforeId, afterId});
        const next = values.slice();
        next.splice(at, 0, {id: item.id, text: item.text, done: item.done === true});
        return save(next);
    }
    // A complete snapshot includes both the stable identity and current text.
    // A newly completed, reopened, edited or removed task invalidates consent.
    function completedSnapshot() {
        return currentItems().filter(item => item.done === true)
            .map(item => ({id: item.id, text: item.text}));
    }
    function sameCompleted(snapshot) {
        const current = completedSnapshot();
        return Array.isArray(snapshot) && snapshot.length > 0 && current.length === snapshot.length
            && current.every((item, index) => snapshot[index] && item.id === snapshot[index].id
                && item.text === snapshot[index].text);
    }
    function reopenCompleted(snapshot) {
        if (!writable) return false;
        const next = Logic.reopenCompleted(currentItems(), snapshot);
        if (!next) {
            message = "완료한 할 일이 바뀌었습니다. 다시 확인하세요.";
            return false;
        }
        return save(next);
    }
    function clearCompleted(snapshot) {
        if (!sameCompleted(snapshot)) {
            message = "완료한 할 일이 바뀌었습니다. 다시 확인하세요.";
            return false;
        }
        const ids = new Set(snapshot.map(item => item.id));
        return save(currentItems().filter(item => !ids.has(item.id)));
    }
    function remove(id, expected) {
        const values = currentItems();
        if (!Logic.taskActionItem(values, id, expected, "remove")) {
            message = "할 일이 바뀌었습니다. 다시 확인하세요.";
            return false;
        }
        return save(values.filter(item => item.id !== id));
    }
}
