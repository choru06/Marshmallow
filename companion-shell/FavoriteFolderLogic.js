// SPDX-License-Identifier: MIT
.pragma library
.import "RecentOpenLogic.js" as RecentOpen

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


// Reorder only a fully validated, unchanged committed list. Normalization is
// not a reorder operation: malformed or duplicate entries must not disappear.
function moveFolder(values, expected, path, direction) {
    if (!Array.isArray(values) || !Array.isArray(expected) || values.length !== expected.length
            || (direction !== -1 && direction !== 1)
            || !values.every((value,index) => value === expected[index])) return null;
    const next = normalizeFolders(values);
    if (next.length !== values.length || !next.every((value,index) => value === values[index])) return null;
    const from = next.indexOf(path), to = from + direction;
    if (from < 0 || to < 0 || to >= next.length) return null;
    [next[from],next[to]] = [next[to],next[from]];
    return next;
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


function searchText(value) {
    return String(value || "").normalize("NFKC").toLowerCase().trim();
}

// An explicit namespace, never an implicit scan of private folder names.
function favoriteQuery(text) {
    const value = searchText(text);
    if (["즐겨찾기", "즐겨찾는 폴더", "favorites", "favorite folders"].includes(value)) return "";
    const match = /^(?:즐겨찾기|즐겨찾는\s*폴더|favorites?|favorite\s+folders?)\s*:\s*(.*)$/.exec(value);
    return match ? match[1].trim().slice(0, 120) : null;
}

function favoriteMatches(values, query) {
    if (typeof query !== "string") return [];
    const terms = searchText(query).slice(0,120).split(/\s+/).filter(Boolean);
    const paths = normalizeFolders(values);
    if (!terms.length) return paths;
    const direct = [], parent = [];
    for (const path of paths) {
        const name = searchText(path === "/" ? path : path.split("/").pop());
        if (terms.every(term => name.includes(term))) direct.push(path);
        else if (terms.every(term => searchText(path).includes(term))) parent.push(path);
    }
    return direct.concat(parent);
}

// The helper returns pathlib.Path.as_uri(), just as the recent-file helper
// does. Compare that canonical encoding before handing it to the desktop
// opener; decoding alone would also accept escaped separators or raw spaces.
function acceptedUri(uri, path) {
    return !!path && folderPath(path) === path && RecentOpen.matches(path, uri);
}


// The search helper returns only literal paths below the explicitly chosen root.
function validSearchResult(row, root) {
    if (!row || !root || folderPath(root) !== root || folderPath(row.path) !== row.path
            || !["file", "folder"].includes(row.kind)) return false;
    const prefix = root === "/" ? "/" : root + "/";
    if (!row.path.startsWith(prefix) || row.path === root) return false;
    const parts = row.path.slice(prefix.length).split("/");
    return parts.length <= 17 && parts.every(part => part && !part.startsWith("."));
}

function validSearchReply(value, root) {
    return !!value && Array.isArray(value.rows) && value.rows.length <= 40
        && typeof value.limited === "boolean" && Number.isSafeInteger(value.skipped)
        && value.skipped >= 0 && value.skipped <= 8192
        && value.rows.every(row => validSearchResult(row, root))
        && new Set(value.rows.map(row => row.path)).size === value.rows.length;
}

function resultFolder(row) {
    if (row.kind === "folder") return row.path;
    return row.path.slice(0, row.path.lastIndexOf("/")) || "/";
}

function validAllSearchReply(value, roots) {
    return Array.isArray(roots) && roots.length > 0 && roots.length <= limit
        && roots.every(root => !!root && folderPath(root) === root) && new Set(roots).size === roots.length
        && !!value && Array.isArray(value.rows) && value.rows.length <= 40
        && typeof value.limited === "boolean" && Number.isSafeInteger(value.skipped)
        && value.skipped >= 0 && value.skipped <= 8192 + limit
        && Number.isSafeInteger(value.failedRoots) && value.failedRoots >= 0 && value.failedRoots <= roots.length
        && (value.failedRoots === 0 || value.limited)
        && value.rows.every(row => row && roots.includes(row.root) && validSearchResult(row, row.root))
        && new Set(value.rows.map(row => row.path)).size === value.rows.length;
}
