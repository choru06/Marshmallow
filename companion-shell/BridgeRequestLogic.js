// SPDX-License-Identifier: MIT
.pragma library

// Quickshell Process accepts literal string argv and a JSON environment map
// of string values or null (unset). Never coerce arbitrary JS/QML values or
// retain mutable caller-owned containers across a process launch.
function copyLaunch(command, environment) {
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
    for (const name of Object.keys(environment)) {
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
    return {command: args, environment: copiedEnvironment};
}
