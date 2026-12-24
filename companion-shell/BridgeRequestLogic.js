// SPDX-License-Identifier: MIT
.pragma library

// Quickshell Process accepts literal string argv and a JSON environment map
// of string values or null (unset). Never coerce arbitrary JS/QML values or
// retain mutable caller-owned containers across a process launch.
function copyLaunch(command, environment, daemon, compositor, standalone) {
    if (!Array.isArray(command)) return null;
    const length = command.length;
    if (!Number.isSafeInteger(length) || length <= 0 || length > 0xffffffff || !environment
            || Object.prototype.toString.call(environment) !== "[object Object]") return null;
    // Bound iteration to the original argv shape. Accessors may otherwise
    // silently truncate a command or extend the validation loop indefinitely.
    const args = [];
    for (let i = 0; i < length; ++i) {
        if (!Object.prototype.hasOwnProperty.call(command, i)) return null;
        const arg = command[i];
        if (typeof arg !== "string" || (i === 0 && !arg) || arg.includes("\0")) return null;
        args.push(arg);
    }
    if (command.length !== length) return null;
    const copiedEnvironment = {};
    const names = Object.keys(environment);
    for (const name of names) {
        // A previous accessor may delete an own key; never copy its prototype fallback.
        if (!Object.prototype.hasOwnProperty.call(environment, name)) return null;
        const value = environment[name];
        // POSIX names must be nonempty, without '=' or NUL. Quickshell also
        // supports null to remove a variable; empty strings are distinct.
        if (!name || name.includes("=") || name.includes("\0")
                || (value !== null && (typeof value !== "string" || value.includes("\0")))) return null;
        // Define an own key even when a literal environment name is __proto__.
        Object.defineProperty(copiedEnvironment, name, {
            value: value, enumerable: true, configurable: true, writable: true
        });
    }
    // Like argv length, the enumerable environment key set must survive
    // validation. In particular, do not silently lose a newly requested unset.
    const finalNames = Object.keys(environment);
    if (finalNames.length !== names.length) return null;
    for (let i = 0; i < finalNames.length; ++i) {
        const name = finalNames[i];
        if (name !== names[i] && !Object.prototype.hasOwnProperty.call(copiedEnvironment, name)) return null;
    }
    const routed = nativeCommand(args, daemon, compositor, standalone);
    return routed ? {command: routed, environment: copiedEnvironment} : null;
}

// Helpers the standalone daemon answers itself (marshmallow-daemon --helper)
// with the same JSON reply, so no Python interpreter is started.
const nativeHelpers = {
    "bridge.py": ["storage", "storage-breakdown", "open-storage-group",
        "external-storage", "open-external-storage", "mount-external-storage", "unmount-external-storage",
        "lock-external-storage", "power-off-external-storage",
        "open-trash", "open-file-manager", "file-place", "file-folder",
        "network-addresses", "network-routing", "network-connectivity-check", "time-settings",
        "sinks", "set-sink", "sound", "volume", "mic", "mic-volume", "desktop-shortcut",
        "capabilities", "session", "session-inhibitors", "wifi-nearby",
        "default-app", "default-apps", "set-default-app", "startup-apps", "startup-apps-run", "printers"],
    "snap_zone_profile.py": ["read", "save", "slots", "slot-read", "slot-save"],
    "session_extras.py": ["paste-key", "palette-pick", "palette-file"],
    "recent_files.py": ["list", "list-properties", "preview", "reveal", "properties", "resolve", "search", "resolve-search"],
    "favorite_folders.py": ["open-result", "search-all-open", "copy-result", "preview-result", "search-all", "search",
        "resolve-result", "validate", "resolve"],
    "recording_result.py": ["inspect", "play"],
    "originals.py": ["--bridge-catalogue", "--bridge-pack"],
    "cli.py": ["--request"],
    "session_diagnostics.py": ["--bridge"]
};
const helperPrefix = {"snap_zone_profile.py": ["snap-zones"], "recording_result.py": ["recording"],
    "recent_files.py": ["recent"], "favorite_folders.py": ["folders"], "originals.py": ["icons"],
    "session_diagnostics.py": ["diagnostics"]};
function nativeCommand(command, daemon, compositor, standalone) {
    if (command[0] !== "python3") return command;
    const at = command[1] === "-B" ? 2 : 1;
    if (command.length < at + 2) return command;
    const script = command[at].slice(command[at].lastIndexOf("/") + 1);
    if (!Object.prototype.hasOwnProperty.call(nativeHelpers, script)
            || !nativeHelpers[script].includes(command[at + 1])) return command;
    const verb = command[at + 1];
    const kind = command[at + 2];
    const power = kind === "reboot" || kind === "poweroff";
    if (verb === "session-inhibitors" || (verb === "session" && power)) {
        // Native confirmation must never degrade to an unchecked or legacy
        // action. Only Plasma and KWin keep their existing plain requests.
        const plain = verb === "session" && command.length === at + 3;
        if (compositor === "kwin" || !daemon) {
            const plasma = !daemon && !compositor && standalone === false && kind === "reboot";
            return plain && (compositor === "kwin" || plasma) ? command : null;
        }
        if (!power || (verb === "session-inhibitors"
                ? command.length !== at + 3
                : command.length !== at + 4 || command[at + 3] !== "--check")) return null;
    }
    if (!daemon) return command;
    // KWin's own screen locker is still reached through bridge.py.
    if (compositor === "kwin" && (verb === "capabilities" || verb === "session")) return command;
    if (script === "cli.py") {
        // Only this one is asked at every start; it falls back to the lab.
        return command.length === at + 3 && command[at].endsWith("/lab/cli.py") && command[at + 2] === '{"op":"overrides"}'
            ? [daemon, "--helper", "app-overrides", command[at]] : command;
    }
    const native = [daemon, "--helper"].concat(helperPrefix[script] || [], command.slice(at + 1));
    if (script === "session_diagnostics.py")
        native.push(command[at].slice(0, -("standalone/" + script).length) + "shell.qml");
    // This one asks the running shell whether its lock screen is up.
    if (verb === "session" && command[at + 2] === "suspend-locked")
        native.push(command[at].slice(0, -script.length) + "shell.qml");
    return native;
}
