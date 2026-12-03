.pragma library

// Keeps a ListModel in step with a list of keys by inserting, removing and
// moving only the rows that changed. Views then keep every other delegate,
// with its scroll position, gesture, animation and timers.

// Steps that turn the rows of a keyed list model into `next`, keeping every
// row whose key stays so views keep its delegate, scroll position and timers.
function keyedPatch(current, next) {
    const rows = Array.from(current);
    const wanted = [];
    for (const key of next) if (!wanted.includes(key)) wanted.push(key);
    const steps = [];
    for (let index = rows.length - 1; index >= 0; --index) {
        if (!wanted.includes(rows[index])) {
            steps.push({op: "remove", index: index});
            rows.splice(index, 1);
        }
    }
    for (let index = 0; index < wanted.length; ++index) {
        if (rows[index] === wanted[index]) continue;
        const from = rows.indexOf(wanted[index]);
        if (from > index) {
            steps.push({op: "move", from: from, to: index});
            rows.splice(index, 0, rows.splice(from, 1)[0]);
        } else {
            steps.push({op: "insert", index: index, key: wanted[index]});
            rows.splice(index, 0, wanted[index]);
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
    for (const step of keyedPatch(current, keys)) {
        if (step.op === "remove") model.remove(step.index, 1);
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
