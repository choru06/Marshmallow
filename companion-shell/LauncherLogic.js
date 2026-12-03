.pragma library

// Index once when installed applications change; typing only filters these records.
function normalized(value) {
    return String(value || "").normalize("NFKC").toLocaleLowerCase().trim();
}

function buildIndex(applications) {
    const seen = Object.create(null);
    const records = [];
    for (const entry of applications) {
        if (!entry || entry.noDisplay || !entry.id || seen[entry.id]) continue;
        seen[entry.id] = true;
        const name = normalized(entry.name || entry.id);
        records.push({
            entry: entry,
            name: name,
            search: normalized([entry.name, entry.genericName, entry.id]
                .concat(Array.from(entry.keywords || [])).join(" ")),
            categories: Array.from(entry.categories || [])
        });
    }
    return records.sort((a, b) => a.name.localeCompare(b.name)
        || String(a.entry.id).localeCompare(String(b.entry.id)));
}

function matches(index, text, category) {
    const query = normalized(text);
    const words = query.split(/\s+/).filter(Boolean);
    const exact = [], prefix = [], other = [];
    for (const record of index) {
        if (category && !record.categories.includes(category)) continue;
        if (!words.every(word => record.search.includes(word))) continue;
        if (query && record.name === query) exact.push(record.entry);
        else if (query && record.name.startsWith(query)) prefix.push(record.entry);
        else other.push(record.entry);
    }
    // Each group keeps the index's stable alphabetical order without another sort.
    return exact.concat(prefix, other);
}

// A bounded arithmetic grammar. No expression is ever passed to eval/Function.
function calculate(text) {
    const input = String(text || "").trim().replace(/×/g, "*").replace(/÷/g, "/").replace(/−/g, "-");
    if (input.length < 3 || input.length > 60 || !/[+\-*/%^]/.test(input)) return "";
    // Dates (2026-12-03, 2026.12.03, 12/03/2026) and phone numbers
    // (010-1234-5678) are searched for, not subtracted.
    if (/^\d{4}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}\.?$/.test(input) || /^\d{1,2}[-./]\d{1,2}[-./]\d{4}$/.test(input)
        || /^0\d{1,2}-\d{3,4}-\d{4}$/.test(input) || /^\+\d{1,3}-\d{1,4}-\d{3,4}-\d{4}$/.test(input)) return "";
    const tokens = [];
    let offset = 0;
    while (offset < input.length) {
        const rest = input.slice(offset);
        const space = /^\s+/.exec(rest);
        if (space) { offset += space[0].length; continue; }
        const number = /^(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)/.exec(rest);
        if (number) {
            tokens.push(Number(number[0].replace(/,/g, "")));
            offset += number[0].length;
            continue;
        }
        const operator = /^(?:\*\*|[+\-*/%^()])/.exec(rest);
        if (!operator) return "";
        tokens.push(operator[0]);
        offset += operator[0].length;
    }
    let at = 0;
    function primary() {
        const token = tokens[at++];
        if (typeof token === "number") return token;
        if (token !== "(") throw new Error("Expected a number");
        const value = sum();
        if (tokens[at++] !== ")") throw new Error("Unclosed parenthesis");
        return value;
    }
    function power() {
        const base = primary();
        if (tokens[at] !== "^" && tokens[at] !== "**") return base;
        at++;
        return Math.pow(base, unary());
    }
    function unary() {
        if (tokens[at] === "+") { at++; return unary(); }
        if (tokens[at] === "-") { at++; return -unary(); }
        return power();
    }
    function product() {
        let value = unary();
        while (["*", "/", "%"].includes(tokens[at])) {
            const operation = tokens[at++];
            const right = unary();
            value = operation === "*" ? value * right : operation === "/" ? value / right : value % right;
        }
        return value;
    }
    function sum() {
        let value = product();
        while (tokens[at] === "+" || tokens[at] === "-") {
            const operation = tokens[at++];
            const right = product();
            value = operation === "+" ? value + right : value - right;
        }
        return value;
    }
    try {
        const value = sum();
        if (at !== tokens.length || !Number.isFinite(value)) return "";
        if (Number.isInteger(value)) return String(value);
        // Remove floating-point noise such as 0.1 + 0.2, without rounding away
        // meaningful integer/fraction digits or multiplying large answers to Infinity.
        const rounded = Number(value.toPrecision(15));
        return String(Math.abs(value - rounded) <= Number.EPSILON * Math.abs(value) ? rounded : value);
    } catch (_) {
        return "";
    }
}
