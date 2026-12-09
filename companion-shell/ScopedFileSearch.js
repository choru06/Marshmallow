// SPDX-License-Identifier: MIT
.pragma library

// A separate namespace, never inferred from a normal application query.
function query(value) {
    const text = String(value || '').normalize('NFKC').trim();
    const match = /^(?:파일\s*검색|file\s+search)(?:\s*:\s*(.*))?$/i.exec(text);
    return match ? (match[1] || '').trim() : null;
}

function validQuery(value) {
    return typeof value === 'string' && value.trim().length > 0 && value.length <= 120;
}

function ticket(generation, query, roots) {
    return {generation: generation, query: query, roots: roots.slice()};
}

function current(request, generation, query, roots, page, composing) {
    return !!request && page === 'apps' && !composing && validQuery(query)
        && request.generation === generation && request.query === query
        && request.roots.length === roots.length
        && request.roots.every((root, index) => root === roots[index]);
}

// QML delegates can receive a copy of a QVariantMap in their model data.
function sameTarget(a, b) {
    return !!a && !!b && a.root === b.root && a.path === b.path && a.kind === b.kind
        && a.openToken === b.openToken;
}

function currentTarget(row, rows, roots) {
    return !!row && rows.includes(row) && roots.includes(row.root);
}

// Closing or switching quick actions invalidates even a reply for the same row.
function actionCurrent(row, epoch, selected, currentEpoch, rows, roots) {
    return epoch === currentEpoch && row === selected && currentTarget(row, rows, roots);
}

function copyResult(value, row) {
    return value && row && value.path === row.path && value.kind === row.kind ? row.path : null;
}

function canOpen(row) {
    return !!row && row.kind === "file" && typeof row.openToken === "string"
        && /^[0-9a-f]{64}$/.test(row.openToken);
}

function previewReply(value, row) {
    return canOpen(row) && !!value && value.path === row.path
        && value.openToken === row.openToken;
}

function openReply(value, row) {
    return previewReply(value, row) && typeof value.uri === "string";
}
