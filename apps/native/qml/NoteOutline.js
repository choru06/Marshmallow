.pragma library

// Top-level ATX headings only. Offsets use UTF-16, like QML TextEdit.
function headings(source) {
    const items = [];
    if (source.length > 131072) return {items: items, limited: true};
    let offset = 0;
    let fence = "";
    for (const raw of source.split("\n")) {
        const line = raw.replace(/\r$/, "");
        const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
        if (fence) {
            if (marker && marker[1][0] === fence[0] && marker[1].length >= fence.length
                    && !marker[2].trim()) fence = "";
        } else if (marker && (marker[1][0] === "~" || !marker[2].includes("`"))) {
            fence = marker[1];
        } else {
            const heading = /^ {0,3}(#{1,6})[ \t]+(.*)$/.exec(line);
            if (heading) {
                const title = heading[2].replace(/(?:^|[ \t]+)#+[ \t]*$/, "").trim();
                if (title) {
                    if (items.length === 256) return {items: items, limited: true};
                    items.push({level: heading[1].length, title: title,
                                start: offset, end: offset + line.length});
                }
            }
        }
        offset += raw.length + 1;
    }
    return {items: items, limited: false};
}
