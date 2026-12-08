.pragma library

// Display only: retain the Decimal string for clipboard, history and arithmetic.
// Never convert to Number (which loses precision beyond 53 bits).
function displayAnswer(answer) {
    const match = /^(-?)([0-9]+)(\.[0-9]+)?$/.exec(answer);
    if (!match || match[2].length <= 3) return answer;
    const digits = match[2];
    const first = digits.length % 3 || 3;
    let grouped = digits.slice(0, first);
    for (let i = first; i < digits.length; i += 3)
        grouped += "," + digits.slice(i, i + 3);
    return match[1] + grouped + (match[3] || "");
}

// Search only local history; preserve exact strings and stable record IDs.
function filterHistory(entries, query) {
    const needle = query.trim().toLowerCase();
    if (!needle) return entries;
    return entries.filter(row => row.expression.toLowerCase().includes(needle)
        || row.answer.toLowerCase().includes(needle)
        || displayAnswer(row.answer).toLowerCase().includes(needle));
}
