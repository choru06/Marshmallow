.pragma library

// Keeps a ListModel in step with a list of keys by inserting, removing and
// moving only the rows that changed. Views then keep every other delegate,
// with its scroll position, gesture, animation and timers.

// Steps that turn the rows of a keyed list model into `next`, keeping every
// row whose key stays so views keep its delegate, scroll position and timers.
function keyedPatch(current, next) {
    const original = Array.from(current);
    const wanted = Array.from(new Set(next));
    const wantedKeys = new Set(wanted);
    const steps = [];
    const rows = [];
    // Descending removal indices remain valid without mutating a shadow array.
    for (let index = original.length - 1; index >= 0; --index) {
        const key = original[index];
        if (!wantedKeys.has(key)) steps.push({op: "remove", index: index});
        else rows.push(key);
    }
    rows.reverse();
    // Initial loads, replacements and ordered insertions need no LIS or
    // indexOf/splice simulation. Surviving rows remain in the same order;
    // ascending insertions already use their final model indices.
    let survivor = 0;
    for (const key of wanted) {
        if (survivor < rows.length && rows[survivor] === key) ++survivor;
    }
    if (survivor === rows.length) {
        survivor = 0;
        for (let index = 0; index < wanted.length; ++index) {
            if (survivor < rows.length && rows[survivor] === wanted[index]) ++survivor;
            else steps.push({op: "insert", index: index, key: wanted[index]});
        }
        return steps;
    }

    // With unique keys, a longest increasing subsequence of old positions
    // is a longest common subsequence of the surviving rows. Leave those
    // rows in place: each other survivor needs at most one single-row move.
    const positions = new Map(rows.map((key, index) => [key, index]));
    const tails = [];
    const previous = [];
    for (let index = 0; index < wanted.length; ++index) {
        if (!positions.has(wanted[index])) continue;
        const position = positions.get(wanted[index]);
        let low = 0;
        let high = tails.length;
        while (low < high) {
            const mid = Math.floor((low + high) / 2);
            if (positions.get(wanted[tails[mid]]) < position) low = mid + 1;
            else high = mid;
        }
        previous[index] = low > 0 ? tails[low - 1] : -1;
        tails[low] = index;
    }
    const stationary = new Set();
    for (let at = tails.length ? tails[tails.length - 1] : -1; at >= 0; at = previous[at])
        stationary.add(wanted[at]);

    // Work backwards, placing new/moved rows before the next target key.
    // Qt ListModel.move uses the final index, after removing the source row.
    for (let index = wanted.length - 1; index >= 0; --index) {
        const key = wanted[index];
        // Stationary rows already exist. Only locate the next target row
        // when an actual edit needs its index, not once per stationary row.
        if (stationary.has(key)) continue;
        const anchor = index + 1 === wanted.length ? rows.length : rows.indexOf(wanted[index + 1]);
        if (!positions.has(key)) {
            steps.push({op: "insert", index: anchor, key: key});
            rows.splice(anchor, 0, key);
        } else {
            const from = rows.indexOf(key);
            const to = anchor - (from < anchor ? 1 : 0);
            if (from !== to) {
                steps.push({op: "move", from: from, to: to});
                rows.splice(to, 0, rows.splice(from, 1)[0]);
            }
        }
    }
    return steps;
}

// Applies keyedPatch to a ListModel whose rows carry `role` as their key.
// `values`, when given, maps each key to further roles of its row; rows that
// stay are updated in place, so their delegates keep their state.
function syncKeyed(model, role, keys, values) {
    const current = [];
    for (let index = 0; index < model.count; ++index) current.push(model.get(index)[role]);
    const steps = keyedPatch(current, keys);
    for (let at = 0; at < steps.length; ++at) {
        const step = steps[at];
        if (step.op === "remove") {
            // Removals are planned in descending order. Adjacent original
            // rows can be removed together with one ListModel notification.
            let first = step.index;
            while (at + 1 < steps.length && steps[at + 1].op === "remove"
                    && steps[at + 1].index === first - 1) {
                first = steps[++at].index;
            }
            model.remove(first, step.index - first + 1);
        }
        else if (step.op === "move") model.move(step.from, step.to, 1);
        else {
            const row = Object.assign({}, values ? values[step.key] : {});
            row[role] = step.key;
            model.insert(step.index, row);
        }
    }
    if (!values) return;
    for (let index = 0; index < model.count; ++index) {
        const row = model.get(index);
        const wanted = values[row[role]] || {};
        for (const name of Object.keys(wanted)) {
            if (row[name] !== wanted[name]) model.setProperty(index, name, wanted[name]);
        }
    }
}
