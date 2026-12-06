// SPDX-License-Identifier: MIT
.pragma library

function normalized(value) {
    return String(value).normalize("NFKC").toLowerCase();
}

function compareText(a, b) {
    const left = normalized(a), right = normalized(b);
    return left < right ? -1 : left > right ? 1 : 0;
}

function comparePath(a, b) {
    return compareText(a, b) || (a < b ? -1 : a > b ? 1 : 0);
}

function visibleRows(rows, query, folder, sort) {
    const words = normalized(query).trim().split(/\s+/).filter(Boolean);
    const result = rows.filter(row => {
        if (folder && row.folder !== folder) return false;
        const searchable = normalized(row.name + " " + row.folder);
        return words.every(word => searchable.includes(word));
    });
    // Stable sort preserves the provider's recency order for equal keys.
    if (sort === "name") result.sort((a, b) => compareText(a.name, b.name));
    else if (sort === "folder") result.sort((a, b) => comparePath(a.folder, b.folder) || compareText(a.name, b.name));
    return result;
}

function folderChoices(rows, selected) {
    // Linux paths are case-sensitive. Normalize for display ordering only.
    const paths = Array.from(new Set(rows.map(row => row.folder)));
    // Keep a missing selection explicit instead of silently broadening a filter
    // when the provider is being refreshed or a folder leaves the recent list.
    if (selected && !paths.includes(selected)) paths.push(selected);
    paths.sort(comparePath);
    return [{id: "", label: "모든 폴더"}].concat(paths.map(path => ({id: path, label: path})));
}
