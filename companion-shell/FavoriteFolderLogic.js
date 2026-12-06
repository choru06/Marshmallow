// SPDX-License-Identifier: MIT
.pragma library

var limit = 20;

function folderPath(value) {
    if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//")
            || value.length > 4096 || /[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(value)) return "";
    const path = value.replace(/\/+$/, "") || "/";
    if (path.includes("//") || path.split("/").some(part => part === "." || part === "..")) return "";
    try { encodeURIComponent(path); } catch (_) { return ""; }
    return path;
}

function normalizeFolders(values) {
    const result = [];
    if (!Array.isArray(values)) return result;
    for (const value of values) {
        const path = folderPath(value);
        if (path && !result.includes(path)) result.push(path);
        if (result.length === limit) break;
    }
    return result;
}

function addFolder(values, value) {
    const folders = normalizeFolders(values), path = folderPath(value);
    if (!path || folders.includes(path) || folders.length >= limit) return null;
    return folders.concat([path]);
}

function removeFolder(values, value) {
    const folders = normalizeFolders(values);
    if (!folders.includes(value)) return null;
    return folders.filter(path => path !== value);
}


// Only a currently visible, explicitly selected record may supply a folder.
// Keep literal path identity; the existing directory helper validates it
// and resolves symlinks before the settings write.
function recentFolderCandidate(rows, id, expected, folders) {
    if (!Array.isArray(rows) || typeof id !== "string" || !/^[0-9a-f]{64}$/.test(id)) return "";
    const row = rows.find(item => item && item.id === id);
    if (!row || row.folder !== expected || !expected || folderPath(expected) !== expected) return "";
    return addFolder(folders, expected) !== null ? expected : "";
}
