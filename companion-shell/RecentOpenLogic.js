// SPDX-License-Identifier: MIT
.pragma library

// The Python helper returns pathlib.Path.as_uri() for the selected literal
// path. Compare canonical encodings, not normalized display text or a generic
// file: scheme. In particular, encoded separators, traversal and double
// decoding must never be interpreted as another target by the desktop opener.
function canonicalUri(path) {
    if (typeof path !== "string" || !path.startsWith("/") || path.includes("//")
            || (path !== "/" && path.endsWith("/"))
            || path.split("/").some(part => part === "." || part === "..")
            || /[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(path))
        return "";
    try {
        return "file://" + path.split("/").map(part =>
            encodeURIComponent(part).replace(/[!'()*]/g,
                char => "%" + char.charCodeAt(0).toString(16).toUpperCase())).join("/");
    } catch (_) { return ""; }
}

function matches(path, uri) {
    const expected = canonicalUri(path);
    return expected !== "" && typeof uri === "string" && uri === expected;
}

// The command owns the same immutable observation from approval to delivery.
function snapshot(row, kind, generation, query, path) {
    if (!row || !["file","folder"].includes(kind) || (kind === "file" && row.canOpen !== true)
            || typeof row.id !== "string" || !canonicalUri(path)) return null;
    return {row, id:row.id, name:row.name, folder:row.folder, canOpen:row.canOpen,
        kind, generation, query, path};
}
function current(intent, rows, generation, query) {
    return !!intent && Array.isArray(rows) && rows.includes(intent.row)
        && intent.generation === generation && intent.query === query
        && intent.row.id === intent.id && intent.row.name === intent.name
        && intent.row.folder === intent.folder && intent.row.canOpen === intent.canOpen;
}
