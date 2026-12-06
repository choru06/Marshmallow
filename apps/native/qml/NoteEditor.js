.pragma library

// Python's storage limit counts Unicode code points, not QString/JS UTF-16 units.
function characterCount(text) {
    let count = 0;
    for (const character of text) count += 1;
    return count;
}

// TextEdit.select() uses UTF-16 positions. Keep the original text and query
// unchanged, so case folding or normalization never shifts a selection.
function matchStarts(text, query) {
    const positions = [];
    if (!query.length) return positions;
    let offset = 0;
    while (offset <= text.length - query.length) {
        const found = text.indexOf(query, offset);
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
        if (characterCount(source.slice(0, a) + text + source.slice(b)) > 65536) return null;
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
    const tasks = lines.map(line => task.exec(line)).filter(match => match);
    const allChecked = tasks.length > 0 && tasks.every(match => match[2] !== " ");
    const replacement = lines.map(line => {
        if (command === "toggleTask")
            return line.replace(task, (_, prefix) => prefix + (allChecked ? "[ ]" : "[x]"));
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


// Match the existing literal, case-sensitive search and UTF-16 positions.
// Check the final code-point budget before allocating a potentially large
// replacement. Never split a surrogate pair or interpret replacement syntax.
function replacementEdit(source, query, replacement, offset, all) {
    if (typeof source !== "string" || typeof query !== "string" || !query.length
            || typeof replacement !== "string" || query === replacement
            || typeof all !== "boolean" || replacement.length > 131072) return null;
    function validText(value) {
        for (const character of value)
            if (character === "\0" || /^[\uD800-\uDFFF]$/.test(character)) return false;
        return true;
    }
    if (!validText(query) || !validText(replacement)) return null;
    const positions = matchStarts(source, query);
    const targets = all ? positions : positions.includes(offset) ? [offset] : [];
    if (!targets.length) return null;
    const count = targets.length;
    if (characterCount(source) + count * (characterCount(replacement) - characterCount(query)) > 65536)
        return null;
    const start = targets[0], end = targets[count - 1] + query.length;
    const pieces = [];
    let cursor = start;
    for (const at of targets) {
        pieces.push(source.slice(cursor, at), replacement);
        cursor = at + query.length;
    }
    const value = pieces.join("");
    return {start:start,end:end,text:value,count:count,caret:start + value.length};
}
