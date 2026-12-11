// SPDX-License-Identifier: MIT
.pragma library

// Block grid resolver for user-arranged app screens.
// Design: docs/APP-LAYOUT-BLOCKS.ko.md §4–§6. Exchange format:
// docs/schemas/app-layout.v1.schema.json. Pure functions only: inputs are never
// mutated and the same input always yields the same output.

var SIZE_CLASSES = ["compact", "medium", "expanded"];
var COLUMNS = {compact: 4, medium: 8, expanded: 12};
var MIN_WIDTH = {compact: 0, medium: 600, expanded: 1024};
var HYSTERESIS = 24;
var MAX_Y = 63;
var MAX_H = 64;
var MAX_CELLS = 32;
var MAX_CONTRACT = 999;
var MAX_NAME = 40;
var KIND = "marshmallow.app-layout";
var SCHEMA = 1;
var ID = /^[a-z][a-z0-9-]{0,31}$/;
var DOCUMENT_KEYS = ["kind", "schema", "app", "contract", "name", "layouts"];
var LAYOUT_KEYS = ["cells"];
var CELL_KEYS = ["block", "x", "y", "w", "h", "variant"];

function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}
function own(object, key) {
    return Object.prototype.hasOwnProperty.call(object, key);
}
function isId(value) {
    return typeof value === "string" && ID.test(value);
}
function isInt(value, low, high) {
    return typeof value === "number" && Number.isInteger(value) && value >= low && value <= high;
}
function rank(sizeClass) {
    return SIZE_CLASSES.indexOf(sizeClass);
}

function columnsFor(sizeClass) {
    return own(COLUMNS, sizeClass) ? COLUMNS[sizeClass] : 0;
}

// Growing switches at the boundary; shrinking keeps the larger class for
// HYSTERESIS px so a window resized across the edge does not flicker.
function sizeClassFor(width, previous) {
    var w = typeof width === "number" && Number.isFinite(width) && width > 0 ? width : 0;
    var raw = w >= MIN_WIDTH.expanded ? "expanded" : w >= MIN_WIDTH.medium ? "medium" : "compact";
    if (rank(previous) > rank(raw) && w >= MIN_WIDTH[previous] - HYSTERESIS) return previous;
    return raw;
}

// ---- document validation (mirrors the JSON Schema) -------------------------

function unknownKeys(object, allowed, path, errors) {
    Object.keys(object).forEach(function (key) {
        if (allowed.indexOf(key) < 0) errors.push({code: "unknownKey", path: path + key});
    });
}
function cellValid(cell, columns) {
    if (!isObject(cell)) return false;
    var keys = Object.keys(cell);
    for (var i = 0; i < keys.length; ++i) if (CELL_KEYS.indexOf(keys[i]) < 0) return false;
    if (!isId(cell.block)) return false;
    if (own(cell, "variant") && !isId(cell.variant)) return false;
    return isInt(cell.x, 0, columns - 1) && isInt(cell.y, 0, MAX_Y)
        && isInt(cell.w, 1, columns) && isInt(cell.h, 1, MAX_H);
}

// Returns a list of {code, path}. Empty means the document is well formed.
function validateDocument(doc) {
    var errors = [];
    if (!isObject(doc)) return [{code: "notObject", path: ""}];
    unknownKeys(doc, DOCUMENT_KEYS, "", errors);
    if (doc.kind !== KIND) errors.push({code: "kind", path: "kind"});
    if (isInt(doc.schema, SCHEMA + 1, Number.MAX_SAFE_INTEGER)) errors.push({code: "newerSchema", path: "schema"});
    else if (doc.schema !== SCHEMA) errors.push({code: "schema", path: "schema"});
    if (!isId(doc.app)) errors.push({code: "app", path: "app"});
    if (!isInt(doc.contract, 1, MAX_CONTRACT)) errors.push({code: "contract", path: "contract"});
    if (own(doc, "name")) {
        // JSON Schema counts code points, not UTF-16 units.
        var length = typeof doc.name === "string" ? Array.from(doc.name).length : 0;
        if (length < 1 || length > MAX_NAME) errors.push({code: "name", path: "name"});
    }
    var layouts = doc.layouts;
    if (!isObject(layouts)) {
        errors.push({code: "layouts", path: "layouts"});
        return errors;
    }
    unknownKeys(layouts, SIZE_CLASSES, "layouts.", errors);
    var present = SIZE_CLASSES.filter(function (cls) { return own(layouts, cls); });
    if (present.length === 0) errors.push({code: "layouts", path: "layouts"});
    present.forEach(function (cls) {
        var layout = layouts[cls];
        var path = "layouts." + cls;
        if (!isObject(layout)) {
            errors.push({code: "cells", path: path});
            return;
        }
        unknownKeys(layout, LAYOUT_KEYS, path + ".", errors);
        if (!Array.isArray(layout.cells) || layout.cells.length > MAX_CELLS) {
            errors.push({code: "cells", path: path + ".cells"});
            return;
        }
        layout.cells.forEach(function (cell, index) {
            if (!cellValid(cell, COLUMNS[cls])) errors.push({code: "cell", path: path + ".cells." + index});
        });
    });
    return errors;
}

// ---- block contract --------------------------------------------------------

// Effective size limits of a block in one size class, widths capped to the grid.
function blockSize(block, sizeClass) {
    var size = isObject(block.size) ? (isObject(block.size[sizeClass]) ? block.size[sizeClass] : block.size.any) : null;
    if (!isObject(size)) return null;
    var columns = COLUMNS[sizeClass];
    var maxW = Math.min(size.maxW, columns);
    return {minW: size.minW, minH: size.minH, maxW: maxW, maxH: size.maxH,
        defaultW: Math.min(size.defaultW, maxW), defaultH: size.defaultH};
}
function sizeValid(block, sizeClass) {
    var size = isObject(block.size) ? (isObject(block.size[sizeClass]) ? block.size[sizeClass] : block.size.any) : null;
    if (!isObject(size)) return false;
    var columns = COLUMNS[sizeClass];
    if (!isInt(size.minW, 1, columns) || !isInt(size.maxW, size.minW, Number.MAX_SAFE_INTEGER)) return false;
    if (!isInt(size.minH, 1, MAX_H) || !isInt(size.maxH, size.minH, MAX_H)) return false;
    return isInt(size.defaultW, size.minW, size.maxW) && isInt(size.defaultH, size.minH, size.maxH);
}

function validateContract(contract) {
    var errors = [];
    if (!isObject(contract)) return [{code: "notObject"}];
    if (!isId(contract.app)) errors.push({code: "app"});
    if (!isInt(contract.version, 1, MAX_CONTRACT)) errors.push({code: "version"});
    if (!Array.isArray(contract.blocks) || contract.blocks.length === 0) {
        errors.push({code: "blocks"});
        return errors;
    }
    var ids = [];
    var primaries = 0;
    contract.blocks.forEach(function (block) {
        if (!isObject(block) || !isId(block.id)) {
            errors.push({code: "blocks"});
            return;
        }
        if (ids.indexOf(block.id) >= 0) errors.push({code: "duplicateBlock", block: block.id});
        ids.push(block.id);
        if (block.role === "primary") ++primaries;
        else if (block.role !== "supporting") errors.push({code: "role", block: block.id});
        ["required", "singleton"].forEach(function (key) {
            if (own(block, key) && typeof block[key] !== "boolean") errors.push({code: key, block: block.id});
        });
        if (!SIZE_CLASSES.every(function (cls) { return sizeValid(block, cls); }))
            errors.push({code: "size", block: block.id});
        if (own(block, "variants")) {
            var variants = block.variants;
            if (!Array.isArray(variants) || variants.length === 0 || !variants.every(isId)
                    || variants.some(function (v, i) { return variants.indexOf(v) !== i; }))
                errors.push({code: "variants", block: block.id});
        }
        if (own(block, "autoClasses") && (!Array.isArray(block.autoClasses)
                || !block.autoClasses.every(function (cls) { return rank(cls) >= 0; })))
            errors.push({code: "autoClasses", block: block.id});
    });
    if (primaries !== 1) errors.push({code: "primary"});
    if (own(contract, "renamed")) {
        if (!isObject(contract.renamed)) errors.push({code: "renamed"});
        else Object.keys(contract.renamed).forEach(function (from) {
            if (!isId(from) || ids.indexOf(contract.renamed[from]) < 0) errors.push({code: "renamed", block: from});
        });
    }
    return errors;
}

// ---- resolution ------------------------------------------------------------

function overlaps(a, b) {
    return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}
function bottom(cells) {
    return cells.reduce(function (low, cell) { return Math.max(low, cell.y + cell.h); }, 0);
}
function readingOrder(a, b) {
    return a.y - b.y || a.x - b.x || a.index - b.index;
}

// Push a cell down until it overlaps none of the placed cells.
function settle(cell, placed) {
    for (;;) {
        var hits = placed.filter(function (other) { return overlaps(cell, other); });
        if (hits.length === 0) return cell;
        cell.y = bottom(hits);
    }
}

// First free (y, x) in reading order that fits a w×h cell.
function firstFit(w, h, columns, placed) {
    for (var y = 0; ; ++y)
        for (var x = 0; x + w <= columns; ++x) {
            var cell = {x: x, y: y, w: w, h: h};
            if (!placed.some(function (other) { return overlaps(cell, other); })) return cell;
        }
}

function columnFree(column, cell, placed) {
    var probe = {x: column, y: cell.y, w: 1, h: cell.h};
    return !placed.some(function (other) { return other !== cell && overlaps(probe, other); });
}

// Source cells for a size class: the document's own layout, a layout scaled
// from the nearest larger class, or null for auto-flow.
function sourceCells(doc, sizeClass) {
    if (!doc) return null;
    if (own(doc.layouts, sizeClass)) return {source: "document", cells: doc.layouts[sizeClass].cells};
    for (var r = rank(sizeClass) + 1; r < SIZE_CLASSES.length; ++r) {
        var from = SIZE_CLASSES[r];
        if (!own(doc.layouts, from)) continue;
        var ratio = COLUMNS[sizeClass] / COLUMNS[from];
        // Scale edges, not widths, so neighbouring cells stay adjacent.
        var cells = doc.layouts[from].cells.map(function (cell) {
            var x = Math.round(cell.x * ratio);
            var right = Math.round((cell.x + cell.w) * ratio);
            var scaled = {block: cell.block, x: x, y: cell.y, w: Math.max(1, right - x), h: cell.h};
            if (own(cell, "variant")) scaled.variant = cell.variant;
            return scaled;
        });
        return {source: "scaled", cells: cells};
    }
    return null;
}

// Resolve a layout document against an app's block contract for one size class.
// Returns {source, cells:[{block,x,y,w,h,variant}], order:[block ids], notices:[{code,block?}]}.
// source is "document", "scaled" or "auto". A missing document (null/undefined)
// silently auto-flows; any other unusable document auto-flows with a notice.
function resolve(doc, contract, sizeClass) {
    if (rank(sizeClass) < 0) throw new Error("unknown size class: " + sizeClass);
    var contractErrors = validateContract(contract);
    if (contractErrors.length > 0)
        throw new Error("invalid block contract: " + contractErrors.map(function (e) { return e.code; }).join(", "));

    var columns = COLUMNS[sizeClass];
    var notices = [];
    var blocks = {};
    contract.blocks.forEach(function (block) { blocks[block.id] = block; });

    var usable = null;
    if (doc !== null && doc !== undefined) {
        var errors = validateDocument(doc);
        if (errors.some(function (e) { return e.code === "newerSchema"; })) notices.push({code: "newerSchema"});
        else if (errors.length > 0) notices.push({code: "invalidDocument"});
        else if (doc.app !== contract.app) notices.push({code: "wrongApp"});
        else usable = doc;
    }
    var picked = sourceCells(usable, sizeClass);
    var source = picked ? picked.source : "auto";
    var renamed = usable && usable.contract < contract.version && isObject(contract.renamed) ? contract.renamed : {};

    // 1. Normalise each cell in document order.
    var seen = {};
    var cells = [];
    (picked ? picked.cells : []).forEach(function (input, index) {
        var id = own(renamed, input.block) ? renamed[input.block] : input.block;
        var block = own(blocks, id) ? blocks[id] : null;
        if (!block) {
            notices.push({code: "unknownBlock", block: input.block});
            return;
        }
        if (block.singleton !== false && own(seen, id)) {
            notices.push({code: "duplicateBlock", block: id});
            return;
        }
        seen[id] = true;
        var variants = Array.isArray(block.variants) ? block.variants : [];
        var variant = variants.length > 0 ? variants[0] : null;
        if (own(input, "variant")) {
            if (variants.indexOf(input.variant) >= 0) variant = input.variant;
            else notices.push({code: "unknownVariant", block: id});
        }
        var size = blockSize(block, sizeClass);
        var w = Math.min(Math.max(input.w, size.minW), size.maxW);
        var h = Math.min(Math.max(input.h, size.minH), size.maxH);
        if (w !== input.w || h !== input.h) notices.push({code: "resized", block: id});
        cells.push({block: id, x: Math.min(input.x, columns - w), y: input.y, w: w, h: h,
            variant: variant, index: index});
    });

    // 2. Place in reading order; later cells are pushed down, never dropped.
    var placed = [];
    cells.slice().sort(readingOrder).forEach(function (cell) {
        var y = cell.y;
        settle(cell, placed);
        if (cell.y !== y) notices.push({code: "moved", block: cell.block});
        placed.push(cell);
    });

    // 3. Required blocks (and auto-flow blocks) the layout lacks.
    var next = cells.length;
    contract.blocks.forEach(function (block) {
        if (own(seen, block.id)) return;
        var auto = source === "auto" && (!Array.isArray(block.autoClasses) || block.autoClasses.indexOf(sizeClass) >= 0);
        if (!block.required && !auto) return;
        var size = blockSize(block, sizeClass);
        var cell = source === "auto" ? firstFit(size.defaultW, size.defaultH, columns, placed)
            : {x: 0, y: bottom(placed), w: size.defaultW, h: size.defaultH};
        cell.block = block.id;
        cell.variant = Array.isArray(block.variants) ? block.variants[0] : null;
        cell.index = next++;
        if (source !== "auto") notices.push({code: "requiredAdded", block: block.id});
        seen[block.id] = true;
        placed.push(cell);
    });

    // 4. The primary block takes free columns beside it, up to its maximum width.
    placed.forEach(function (cell) {
        if (blocks[cell.block].role !== "primary") return;
        var maxW = blockSize(blocks[cell.block], sizeClass).maxW;
        while (cell.w < maxW && cell.x + cell.w < columns && columnFree(cell.x + cell.w, cell, placed)) ++cell.w;
        while (cell.w < maxW && cell.x > 0 && columnFree(cell.x - 1, cell, placed)) { --cell.x; ++cell.w; }
    });

    var ordered = placed.slice().sort(readingOrder).map(function (cell) {
        return {block: cell.block, x: cell.x, y: cell.y, w: cell.w, h: cell.h, variant: cell.variant};
    });
    return {source: source, cells: ordered,
        order: ordered.map(function (cell) { return cell.block; }), notices: notices};
}
