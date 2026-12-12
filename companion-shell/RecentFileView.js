// SPDX-License-Identifier: MIT
.pragma library

function normalized(value) {
    return String(value).normalize("NFKC").toLowerCase();
}

function lexical(a, b) {
    return a < b ? -1 : a > b ? 1 : 0;
}

// Match the file browser's numeric segment ordering without Number coercion.
// Compare all numeric values before using leading zero lengths as tie-breaks.
function textKey(value) {
    const parts = normalized(value).split(/([0-9]+)/);
    return parts.map((part, index) => index % 2
        ? {digits: part.replace(/^0+/, "") || "0", width: part.length}
        : part);
}

function compareKeys(left, right) {
    let padding = 0;
    for (let i = 0; i < Math.min(left.length, right.length); i++) {
        let order;
        if (i % 2) {
            const l = left[i], r = right[i];
            order = l.digits.length - r.digits.length || lexical(l.digits, r.digits);
            if (!padding) padding = l.width - r.width;
        } else order = lexical(left[i], right[i]);
        if (order) return order;
    }
    return left.length - right.length || padding;
}

function compareText(a, b) {
    const left = normalized(a).split(/([0-9]+)/), right = normalized(b).split(/([0-9]+)/);
    let padding = 0;
    for (let i = 0; i < Math.min(left.length, right.length); i++) {
        let order;
        if (i % 2) {
            const l = left[i].replace(/^0+/, "") || "0";
            const r = right[i].replace(/^0+/, "") || "0";
            order = l.length - r.length || lexical(l, r);
            if (!padding) padding = left[i].length - right[i].length;
        } else order = lexical(left[i], right[i]);
        if (order) return order;
    }
    return left.length - right.length || padding;
}

function comparePath(a, b) {
    return compareText(a, b) || (a < b ? -1 : a > b ? 1 : 0);
}

// A sort owns its keys: no stale metadata or private path survives a refresh.
// Lazily prepare each distinct string only if a comparison actually needs it.
function naturalComparator(pathOrder) {
    const keys = new Map();
    function get(value) {
        if (!keys.has(value)) keys.set(value, textKey(value));
        return keys.get(value);
    }
    return (a, b) => a === b ? 0 : compareKeys(get(a), get(b)) || (pathOrder ? lexical(a, b) : 0);
}

// The last literal dot after a non-dot character defines the suffix.
// Leading-dot names and trailing dots alone do not define an extension.
function extensionOf(name) {
    const dot = name.lastIndexOf(".");
    if (dot < 0 || dot === name.length - 1 || !/[^.]/.test(name.slice(0, dot))) return "none";
    return name.slice(dot).toLowerCase();
}

function extensionChoices(rows, selected) {
    const extensions = Array.from(new Set(rows.map(row => extensionOf(row.name))));
    if (selected && !extensions.includes(selected)) extensions.push(selected);
    const compare = naturalComparator(true);
    extensions.sort((a, b) => a === "none" ? 1 : b === "none" ? -1 : compare(a, b));
    return [{id: "", label: "모든 확장자"}].concat(extensions.map(id => ({id, label: id === "none" ? "확장자 없음" : id})));
}

// Keep the original NFKC comparison and only project modern Hangul
// syllables when a query contains a pure initial-consonant term.
function initialKey(text) {
    return text.replace(/[가-힣]/g, ch => String.fromCharCode(0x1100 + Math.floor((ch.charCodeAt(0) - 0xac00) / 588)));
}

function visibleRows(rows, query, folder, sort, extension) {
    const needle = normalized(query).trim();
    const quoted = needle.length > 2 && needle.startsWith('"') && needle.endsWith('"');
    const words = quoted ? [needle.slice(1, -1)] : needle.split(/\s+/).filter(Boolean);
    const literal = [], initials = [];
    for (const word of words)
        (!quoted && /^[\u1100-\u1112]+$/.test(word) ? initials : literal).push(word);
    const result = rows.filter(row => {
        if (folder && row.folder !== folder) return false;
        if (extension && extensionOf(row.name) !== extension) return false;
        if (!words.length) return true;
        const searchable = normalized(row.name + " " + row.folder);
        if (!literal.every(word => searchable.includes(word))) return false;
        let projected;
        for (const word of initials) {
            if (searchable.includes(word)) continue;
            if (projected === undefined) projected = initialKey(searchable);
            if (!projected.includes(word)) return false;
        }
        return true;
    });
    // Stable sort preserves the provider's recency order for equal keys.
    if (sort === "name") {
        const compare = naturalComparator(false);
        result.sort((a, b) => compare(a.name, b.name));
    } else if (sort === "folder") {
        const folders = naturalComparator(true), names = naturalComparator(false);
        result.sort((a, b) => folders(a.folder, b.folder) || names(a.name, b.name));
    }
    else if (metadataSort(sort) && validMetadataRows(result)) {
        const direction = sort.endsWith("-desc") ? -1 : 1;
        result.sort((a, b) => direction * (sort.startsWith("size-")
            ? compareByteCounts(a.sizeBytes, b.sizeBytes) : a.modifiedMs - b.modifiedMs));
    }
    return result;
}

function folderChoices(rows, selected) {
    // Linux paths are case-sensitive. Normalize for display ordering only.
    const paths = Array.from(new Set(rows.map(row => row.folder)));
    // Keep a missing selection explicit instead of silently broadening a filter
    // when the provider is being refreshed or a folder leaves the recent list.
    if (selected && !paths.includes(selected)) paths.push(selected);
    paths.sort(naturalComparator(true));
    return [{id: "", label: "모든 폴더"}].concat(paths.map(path => ({id: path, label: path})));
}

// Copy the displayed snapshot, not a URI or shell command. Never normalize
// names: Unicode spelling and case can identify different Linux files.
function copyValue(row, kind) {
    if (!row || !["name", "path"].includes(kind)) return null;
    const name = row.name, folder = row.folder;
    const unsafe = /[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/;
    if (typeof name !== "string" || !name.length || name.length > 4096
            || name === "." || name === ".." || name.includes("/") || unsafe.test(name)) return null;
    if (typeof folder !== "string" || !folder.startsWith("/") || folder.length > 8192
            || unsafe.test(folder) || folder.includes("//")
            || (folder !== "/" && folder.endsWith("/"))
            || folder.split("/").some(part => part === "." || part === "..")) return null;
    return kind === "name" ? name : (folder === "/" ? folder : folder + "/") + name;
}

// Expansion belongs to one visible record, never to a delegate index.
function retainedExpandedId(rows, current) {
    return rows.some(row => row.id === current) ? current : "";
}

function toggleExpandedId(rows, current, requested) {
    const retained = retainedExpandedId(rows, current);
    if (!retainedExpandedId(rows, requested)) return retained;
    return retained === requested ? "" : requested;
}

// Byte counts are decimal strings so a large off_t never loses precision.
function validProperties(value, id) {
    return !!value && /^[0-9a-f]{64}$/.test(id) && value.id === id
        && typeof value.sizeBytes === "string" && /^(0|[1-9][0-9]{0,18})$/.test(value.sizeBytes)
        && !/\s/.test(value.sizeBytes)
        && (value.sizeBytes.length < 19 || value.sizeBytes <= "9223372036854775807")
        && Number.isSafeInteger(value.modifiedMs) && Math.abs(value.modifiedMs) <= 8640000000000000;
}

function formatSize(bytes) {
    return bytes.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + " B";
}

function retainPropertiesId(rows, current, compact, expanded) {
    if (compact && current !== expanded) return "";
    return retainedExpandedId(rows, current);
}

// Only explicit metadata sort modes require the enriched list response.
function metadataSort(mode) {
    return ["size-desc", "size-asc", "modified-desc", "modified-asc"].includes(mode);
}

function validMetadataRows(rows) {
    return Array.isArray(rows) && rows.every(row => row && validProperties(row, row.id));
}

// Compare canonical unsigned decimal strings without rounding large off_t values.
function compareByteCounts(a, b) {
    return a.length - b.length || (a < b ? -1 : a > b ? 1 : 0);
}

// Preview only the formats supported by the bounded Python helper.
function previewKind(row) {
    if (!row || row.canOpen !== true || typeof row.name !== "string") return "";
    const extension = extensionOf(row.name);
    if ([".txt", ".md", ".csv", ".log"].includes(extension)) return "text";
    if ([".png", ".jpg", ".jpeg", ".webp"].includes(extension)) return "image";
    if (extension === ".pdf") return "pdf";
    return "";
}

function validPreview(value, row) {
    return !!value && !!row && /^[0-9a-f]{64}$/.test(row.id) && value.id === row.id
        && validPreviewContent(value, previewKind(row));
}

// The selected target is checked by the caller (recent id or scoped path).
function validPreviewContent(value, kind) {
    if (!value || !["text", "image", "pdf"].includes(kind) || value.kind !== kind) return false;
    if (value.kind === "text") return typeof value.text === "string" && value.text.length <= 4096
        && value.text.split("\n").length <= 24 && typeof value.truncated === "boolean"
        && !/[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(value.text);
    return Number.isSafeInteger(value.width) && Number.isSafeInteger(value.height)
        && value.width > 0 && value.height > 0 && value.width * value.height <= 12000000
        && (value.kind !== "pdf" || (value.width <= 320 && value.height <= 320))
        && typeof value.png === "string" && value.png.length <= 699052 && value.png.length % 4 === 0
        && value.png.startsWith("iVBORw0KGgo") && /^[A-Za-z0-9+/]+={0,2}$/.test(value.png)
        && !/\s/.test(value.png);
}
