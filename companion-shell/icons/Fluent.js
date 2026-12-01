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
    "preferences-desktop-color": "palette", "video-display-brightness": "sun"
};
var names = ["bell", "home", "apps", "windows", "search", "settings", "swap", "columns", "grid",
             "speaker", "sun", "dismiss", "restore", "keyboard", "palette", "list",
             // Drawn for this shell, not from the Fluent set.
             "wifi", "bluetooth", "next", "back", "display", "battery", "moon", "pin",
             "lock", "logout", "restart", "power", "play", "pause", "skip-next", "skip-back", "timer", "camera", "edit", "help"];

function urlFor(id) {
    var name = aliases[id] || id;
    return names.indexOf(name) >= 0 ? Qt.resolvedUrl(name + ".svg") : "";
}
