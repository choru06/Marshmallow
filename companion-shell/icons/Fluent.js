.pragma library

var aliases = {
    "notifications": "bell", "user-home": "home", "go-home": "home",
    "view-grid": "apps", "view-app-grid": "apps", "application-menu": "apps",
    "preferences-system-windows": "windows", "window-duplicate": "windows",
    "preferences-system": "settings", "configure": "settings",
    "edit-find": "search", "system-search": "search",
    "view-split-left-right": "columns", "view-split-top-bottom": "columns",
    "view-grid-symbolic": "grid", "view-restore": "restore", "edit-undo": "restore",
    "go-previous": "back", "window-close": "dismiss",
    "audio-volume-high": "speaker", "input-keyboard": "keyboard",
    "preferences-desktop-color": "palette", "video-display-brightness": "sun",
    "office-calendar": "calendar", "appointment": "calendar", "date": "calendar",
    "note": "memo", "notes": "memo", "document-edit": "memo",
    "task": "tasks", "todo": "tasks", "checklist": "tasks",
    "weather-clear": "weather", "weather-clouds": "weather",
    "remote-control": "remote", "utilities": "tools", "toolbox": "tools",
    "sparkles": "sparkle", "magic": "sparkle", "edit-paste": "clipboard",
    "favorite": "heart", "favourite": "heart", "audio-volume-muted": "volume-mute",
    "audio-volume-off": "volume-mute", "audio-input-microphone": "microphone", "processor": "cpu",
    "night-light-symbolic": "night-light", "redshift": "night-light"
};
var names = ["bell", "home", "apps", "windows", "search", "settings", "swap", "columns", "grid",
             "speaker", "sun", "dismiss", "restore", "keyboard", "palette", "list",
             // Drawn for this shell, not from the Fluent set.
             "wifi", "bluetooth", "next", "back", "display", "battery", "moon", "pin",
             "lock", "logout", "restart", "power", "play", "pause", "skip-next", "skip-back", "timer", "camera", "edit", "help",
             "calendar", "memo", "tasks", "weather", "remote", "tools", "sparkle",
             "clipboard", "heart", "volume-mute", "cpu", "microphone", "night-light", "check"];

function urlFor(id) {
    var name = aliases[id] || id;
    return names.indexOf(name) >= 0 ? Qt.resolvedUrl(name + ".svg") : "";
}
