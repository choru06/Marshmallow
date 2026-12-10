.pragma library

// Python's storage limit counts Unicode code points, not QString/JS UTF-16 units.
function characterCount(text) {
    // Korean, Latin and other BMP text can use the UTF-16 length directly.
    // Keep the original Unicode iterator for text containing high surrogates.
    if (!/[\uD800-\uDBFF]/.test(text)) return text.length;
    let count = 0;
    for (const character of text) count += 1;
    return count;
}

// TextEdit uses original UTF-16 positions. Simple Unicode case matching
// avoids lowercasing a copy whose offsets might change.
function literalMatcher(query, ignoreCase) {
    if (ignoreCase !== true) return (text, offset) => text.indexOf(query, offset);
    const pattern = new RegExp(query.replace(/[.*+?^$(){}|[\]\\]/g, "\\$&"), "giu");
    return (text, offset) => {
        pattern.lastIndex = offset;
        let match;
        while ((match = pattern.exec(text)) !== null) {
            // All consumers share fixed-width UTF-16 positions.
            if (match[0].length === query.length) return match.index;
        }
        return -1;
    };
}
function matchStarts(text, query, ignoreCase = false) {
    const positions = [];
    if (!query.length) return positions;
    const find = literalMatcher(query, ignoreCase);
    let offset = 0;
    while (offset <= text.length - query.length) {
        const found = find(text, offset);
        if (found < 0) break;
        positions.push(found);
        offset = found + query.length;
    }
    return positions;
}

function stepMatch(count, current, direction) {
    if (!count) return -1;
    if (current < 0 || current >= count) return direction < 0 ? count - 1 : 0;
    return (current + (direction < 0 ? -1 : 1) + count) % count;
}

// Sorted non-overlapping UTF-16 starts. Navigate relative to the editor
// caret or selection rather than jumping to the first/last document match.
// An empty selection inside a match includes that match in either direction.
function stepFromSelection(positions, queryLength, start, end, direction) {
    const count = positions.length;
    if (!count) return -1;
    if (!Number.isInteger(queryLength) || queryLength <= 0
            || !Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end < start)
        return stepMatch(count, -1, direction);
    const caret = start === end;
    // Search for the first start >= threshold. For a caret, forward includes
    // a match containing it; backward includes one that starts before it.
    const threshold = direction < 0
        ? (caret ? start : start - queryLength + 1)
        : (caret ? end - queryLength + 1 : end);
    let low = 0, high = count;
    while (low < high) {
        const mid = low + Math.floor((high - low) / 2);
        if (positions[mid] < threshold) low = mid + 1;
        else high = mid;
    }
    if (direction < 0) return low > 0 ? low - 1 : count - 1;
    return low < count ? low : 0;
}

// Qt's text setters skip identical strings. Force a real replacement when a
// loaded/discarded document happens to have the same text and undo history.
function resetText(control, value) {
    if (control.text === value && (control.canUndo || control.canRedo))
        control.text = value.length ? "" : " ";
    control.text = value;
}

// All ranges are UTF-16 offsets, like TextEdit. Return a local replacement,
// never a new document assignment (which would discard native undo history).
function formatEdit(source, start, end, command) {
    function validOffset(offset) {
        if (!Number.isInteger(offset) || offset < 0 || offset > source.length) return false;
        return !(offset > 0 && offset < source.length
            && /[\uD800-\uDBFF]/.test(source.charAt(offset - 1))
            && /[\uDC00-\uDFFF]/.test(source.charAt(offset)));
    }
    if (!validOffset(start) || !validOffset(end) || start > end) return null;
    function result(a, b, text, selectionStart, selectionEnd) {
        if (text === source.slice(a, b)) return null;
        // UTF-16 length is an upper bound on code points. Most edits fit
        // without allocating or scanning a second copy of the document.
        if (source.length - (b - a) + text.length > 65536
                && characterCount(source.slice(0, a) + text + source.slice(b)) > 65536) return null;
        return {start: a, end: b, text, selectionStart, selectionEnd};
    }
    if (command === "bold" || command === "italic" || command === "code") {
        let value = source.slice(start, end);
        if (value.includes("\n")) return null;
        if (command !== "code" && value.length) {
            const trimmed = value.trim();
            if (!trimmed) return null;
            start += value.indexOf(trimmed);
            end = start + trimmed.length;
            value = trimmed;
        }
        let marker = command === "bold" ? "**" : "*";
        let pad = "";
        if (command === "code") {
            const runs = value.match(/`+/g) || [];
            marker = "`".repeat(runs.reduce((longest, run) => Math.max(longest, run.length), 0) + 1);
            if (value.startsWith("`") || value.endsWith("`")
                    || (value.startsWith(" ") && value.endsWith(" ") && value.trim())) pad = " ";
        }
        const prefix = marker + pad;
        return result(start, end, prefix + value + pad + marker,
                      start + prefix.length, start + prefix.length + value.length);
    }
    if (!["heading", "bullet", "quote", "checklist", "toggleTask"].includes(command)) return null;
    const lineStart = start === 0 ? 0 : source.lastIndexOf("\n", start - 1) + 1;
    // A selection ending exactly at the next line's start excludes that line.
    const last = end > start && source.charAt(end - 1) === "\n" ? end - 1 : end;
    const newline = source.indexOf("\n", last);
    const lineEnd = newline < 0 ? source.length : newline;
    const lines = source.slice(lineStart, lineEnd).split("\n");
    const task = /^([ \t]*[-+*][ \t]+)\[([ xX])\](?=[ \t]|$)/;
    // A selected task may be inside a fence opened before the selection.
    // Scan only to the end of the selected lines and preserve code verbatim.
    let taskLines = null;
    let allChecked = false;
    if (command === "toggleTask") {
        let fence = "", foundTask = false;
        allChecked = true;
        const updateFence = line => {
            // Accept the full suffix first, then enforce the original dot
            // grammar. Avoid retrying a long marker run at each invalid suffix.
            let marker = /^ {0,3}(`{3,}|~{3,})([\s\S]*)$/.exec(line.replace(/\r$/, ""));
            if (marker && /[\r\u2028\u2029]/.test(marker[2])) marker = null;
            if (fence) {
                if (marker && marker[1][0] === fence[0] && marker[1].length >= fence.length
                        && /^[ \t]*$/.test(marker[2])) fence = "";
                return true;
            }
            if (marker && (marker[1][0] === "~" || !marker[2].includes("`"))) {
                fence = marker[1];
                return true;
            }
            return false;
        };
        if (lineStart > 0)
            for (const line of source.slice(0, lineStart - 1).split("\n")) updateFence(line);
        taskLines = lines.map(line => {
            if (updateFence(line)) return false;
            const match = task.exec(line);
            if (!match) return false;
            foundTask = true;
            if (match[2] === " ") allChecked = false;
            return true;
        });
        allChecked = foundTask && allChecked;
    }
    const replacement = lines.map((line, index) => {
        if (command === "toggleTask")
            return taskLines[index] ? line.replace(task, (_, prefix) => prefix + (allChecked ? "[ ]" : "[x]")) : line;
        if (!line.trim() && lines.length > 1) return line;
        const indent = /^[ \t]*/.exec(line)[0];
        const content = line.slice(indent.length);
        if (command === "heading") return /^#{1,6}(?:\s|$)/.test(content) ? line : indent + "## " + content;
        if (command === "quote") return /^>/.test(content) ? line : indent + "> " + content;
        if (command === "bullet") return /^[-+*](?:\s|$)/.test(content) ? line : indent + "- " + content;
        if (task.test(line)) return line;
        const bullet = /^([-+*])(?:[ \t]+|$)/.exec(content);
        return indent + (bullet ? bullet[1] : "-") + " [ ] " + (bullet ? content.slice(bullet[0].length) : content);
    }).join("\n");
    if (start !== end) return result(lineStart, lineEnd, replacement, lineStart, lineStart + replacement.length);
    const caret = Math.min(lineStart + replacement.length, Math.max(lineStart, start + replacement.length - (lineEnd - lineStart)));
    return result(lineStart, lineEnd, replacement, caret, caret);
}


// Match the selected literal search mode and original UTF-16 positions.
// Preview counts matches without building the replacement string or storing
// every position. The edit path collects positions only for replace-all.
function scanReplacement(source, query, replacement, offset, all, collectPositions, ignoreCase = false) {
    if (typeof source !== "string" || typeof query !== "string" || !query.length
            || typeof replacement !== "string" || (query === replacement && ignoreCase !== true)
            || typeof all !== "boolean" || replacement.length > 131072
            || (!all && (!Number.isInteger(offset) || offset < 0))) return null;
    function validText(value) {
        for (const character of value)
            if (character === "\0" || /^[\uD800-\uDFFF]$/.test(character)) return false;
        return true;
    }
    if (!validText(query) || !validText(replacement)) return null;
    const positions = collectPositions ? [] : null;
    const find = literalMatcher(query, ignoreCase);
    let count = 0, start = -1, end = -1, cursor = 0;
    while (cursor <= source.length - query.length) {
        const found = find(source, cursor);
        if (found < 0 || (!all && found > offset)) break;
        cursor = found + query.length;
        // A single replacement still follows the original non-overlapping
        // search from the beginning, but never scans beyond the chosen match.
        if (!all && found !== offset) continue;
        // Already identical occurrences are not edits.
        if (ignoreCase === true && source.slice(found, cursor) === replacement) {
            if (!all) break;
            continue;
        }
        if (count === 0) start = found;
        end = cursor;
        count++;
        if (positions) positions.push(found);
        if (!all) break;
    }
    if (!count || characterCount(source) + count * (characterCount(replacement) - characterCount(query)) > 65536)
        return null;
    return {start, end, count, positions};
}

function replacementPlan(source, query, replacement, offset, all, ignoreCase = false) {
    const plan = scanReplacement(source, query, replacement, offset, all, false, ignoreCase);
    return plan ? {start:plan.start, end:plan.end, count:plan.count} : null;
}

function replacementEdit(source, query, replacement, offset, all, ignoreCase = false) {
    const plan = scanReplacement(source, query, replacement, offset, all, all, ignoreCase);
    if (!plan) return null;
    const {start, end, count, positions} = plan;
    if (count === 1)
        return {start,end,text:replacement,count,caret:start + replacement.length};
    const pieces = [];
    let cursor = start;
    for (const at of positions) {
        pieces.push(source.slice(cursor, at), replacement);
        cursor = at + query.length;
    }
    const value = pieces.join("");
    return {start,end,text:value,count,caret:start + value.length};
}
