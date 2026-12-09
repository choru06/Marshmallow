.pragma library

// Top-level ATX and unambiguous Setext paragraphs. Offsets use UTF-16,
// like QML TextEdit. Preserve original CR/LF widths; never rewrite the note.
function headings(source) {
    const items = [];
    if (source.length > 131072) return {items: items, limited: true};
    let offset = 0, fence = "", paragraph = null, blocked = false;
    const lines = source.split(/(\r\n|\r|\n)/);
    for (let i = 0; i < lines.length; i += 2) {
        const line = lines[i], end = offset + line.length;
        const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
        let heading = null;
        if (fence) {
            if (marker && marker[1][0] === fence[0] && marker[1].length >= fence.length
                    && /^[ \t]*$/.test(marker[2])) fence = "";
        } else if (marker && (marker[1][0] === "~" || !marker[2].includes("`"))) {
            fence = marker[1];
            paragraph = null;
            blocked = false;
        } else {
            const atx = /^ {0,3}(#{1,6})(?:[ \t]+(.*)|$)$/.exec(line);
            const underline = /^ {0,3}(=+|-+)[ \t]*$/.exec(line);
            if (atx) {
                const title = (atx[2] || "").replace(/(?:^|[ \t]+)#+[ \t]*$/, "").trim();
                if (title) heading = {level: atx[1].length, title, start: offset, end};
                paragraph = null;
                blocked = false;
            } else if (underline && paragraph && !blocked) {
                heading = {level: underline[1][0] === "=" ? 1 : 2,
                    title: paragraph.parts.join(" "), start: paragraph.start, end};
                paragraph = null;
            } else if (/^[ \t]*$/.test(line)) {
                paragraph = null;
                blocked = false;
            } else if (/^(?: {4}| {0,3}\t| {0,3}(?:>|<|\[[^\]]+\]:|(?:[-+*]|\d{1,9}[.)])(?:[ \t]|$)))/.test(line)
                    || /^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$/.test(line)
                    || underline || marker) {
                // Do not infer headings from ambiguous container continuations.
                paragraph = null;
                blocked = true;
            } else if (!blocked) {
                if (!paragraph) paragraph = {start: offset, parts: []};
                paragraph.parts.push(line.trim());
            }
        }
        if (heading) {
            if (items.length === 256) return {items, limited: true};
            items.push(heading);
        }
        offset = end + (lines[i + 1] || "").length;
    }
    return {items, limited: false};
}
