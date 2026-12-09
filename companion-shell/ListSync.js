.pragma library

/* LIS append fast path adapted from Vue core v3.5.26 getSequence.
 * https://github.com/vuejs/core/blob/c68bebfa6da687c2f734dac1aa2c5b51126c3ff0/packages/runtime-core/src/renderer.ts
 * Changes: preserve exact lower-bound tie semantics and stationary row
 * indices, store numeric old positions separately, omit Vue VNode handling.
 *
 * The MIT License (MIT)
 *
 * Copyright (c) 2018-present, Yuxi (Evan) You and Vue contributors
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 * THE SOFTWARE.
 */

// Keeps a ListModel in step with a list of keys by inserting, removing and
// moving only the rows that changed. Views then keep every other delegate,
// with its scroll position, gesture, animation and timers.

// Steps that turn the rows of a keyed list model into `next`, keeping every
// row whose key stays so views keep its delegate, scroll position and timers.
function keyedPatch(current, next) {
    let rows = Array.from(current);
    const wanted = Array.from(new Set(next));
    // Status-only updates are common. The deduplicated target already
    // proves uniqueness when its length and order equal the original.
    if (rows.length === wanted.length && rows.every((key, index) => key === wanted[index]))
        return [];
    const wantedKeys = new Set(wanted);
    const steps = [];
    // Recover a model containing duplicate keys, retaining the first
    // delegate for each wanted key before the unique-key LIS algorithm.
    const first = new Map();
    for (let index = 0; index < rows.length; ++index)
        if (wantedKeys.has(rows[index]) && !first.has(rows[index]))
            first.set(rows[index], index);
    for (let index = rows.length - 1; index >= 0; --index) {
        if (first.get(rows[index]) !== index)
            steps.push({op: "remove", index: index});
    }
    // Compact surviving rows once, rather than shifting the array per removal.
    if (steps.length) {
        let write = 0;
        for (let index = 0; index < rows.length; ++index)
            if (first.get(rows[index]) === index) rows[write++] = rows[index];
        rows.length = write;
    }
    // An order-preserving edit needs only removals and insertions.
    // Avoid the LIS, position map and simulated array shifts entirely.
    // The backward traversal gives exactly the old insertion indices:
    // inserts to the right cannot shift an earlier surviving anchor.
    let survivor = 0;
    for (const key of wanted) {
        if (!first.has(key)) continue;
        if (rows[survivor] !== key) break;
        ++survivor;
    }
    if (survivor === rows.length) {
        let anchor = rows.length;
        for (let i = wanted.length - 1; i >= 0; --i) {
            if (first.has(wanted[i])) --anchor;
            else steps.push({op: "insert", index: anchor, key: wanted[i]});
        }
        return steps;
    }

    // With unique keys, a longest increasing subsequence of old positions
    // is a longest common subsequence of the surviving rows. Leave those
    // rows in place: each other survivor needs at most one single-row move.
    const positions = new Map(rows.map((key, index) => [key, index]));
    const tails = [], tailPositions = [];
    const previous = [];
    let insertionRuns = 0, inInsertionRun = false;
    for (let index = 0; index < wanted.length; ++index) {
        const position = positions.get(wanted[index]);
        if (position === undefined) {
            if (!inInsertionRun) ++insertionRuns;
            inInsertionRun = true;
            continue;
        }
        inInsertionRun = false;
        // Vue's getSequence append path: increasing positions need no search.
        // Keep numeric tails alongside their target indices so binary search
        // does not repeatedly look up keys in the position map.
        let low = tails.length;
        if (low > 0 && tailPositions[low - 1] >= position) {
            let high = low - 1;
            low = 0;
            while (low < high) {
                const mid = Math.floor((low + high) / 2);
                if (tailPositions[mid] < position) low = mid + 1;
                else high = mid;
            }
        }
        previous[index] = low > 0 ? tails[low - 1] : -1;
        tails[low] = index;
        tailPositions[low] = position;
    }
    const stationary = new Set();
    for (let at = tails.length ? tails[tails.length - 1] : -1; at >= 0; at = previous[at])
        stationary.add(wanted[at]);

    // Sparse edits and ordered insertions keep the low-overhead array path.
    // Many separate insertion runs are also dense work even with one move.
    // A single long insertion run remains cheap on the array path.
    if (rows.length >= 4096 && (rows.length - stationary.size >= 2048 || insertionRuns >= 2048)
            && rows.every(key => typeof key === "string")
            && wanted.every(key => typeof key === "string"))
        return densePatch(rows, wanted, positions, stationary, steps);

    // Work backwards, placing new/moved rows before the next target key.
    // Qt ListModel.move uses the final index, after removing the source row.
    for (let index = wanted.length - 1; index >= 0; --index) {
        const key = wanted[index];
        // Stationary rows already exist. Only locate the next target row
        // when an actual edit needs its index, not once per stationary row.
        if (stationary.has(key)) continue;
        const anchor = index + 1 === wanted.length ? rows.length : rows.indexOf(wanted[index + 1]);
        if (!positions.has(key)) {
            // A run of new keys is placed at the same anchor in reverse
            // order. Preserve the single-row step contract, but find the
            // anchor and rebuild the simulated array only once per run.
            let first = index;
            while (first > 0 && !positions.has(wanted[first - 1])) --first;
            for (let at = index; at >= first; --at)
                steps.push({op: "insert", index: anchor, key: wanted[at]});
            if (first === index) rows.splice(anchor, 0, key);
            else rows = rows.slice(0, anchor).concat(wanted.slice(first, index + 1), rows.slice(anchor));
            index = first;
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

// Dense reorders reserve stable slots for old rows and their final locations.
// A Fenwick tree counts occupied slots, giving each live index in O(log n).
// The reverse traversal is identical to the array planner: a final slot is
// before the next stationary row (or at the tail), and processed rows stay
// in final order. Unprocessed rows retain their original slots.
function densePatch(rows, wanted, positions, stationary, steps) {
    const original = new Int32Array(rows.length);
    const target = new Int32Array(wanted.length);
    const tree = new Int32Array(rows.length + wanted.length + 1);
    let slot = 0, at = 0;
    for (let i = 0; i < rows.length; ++i) {
        if (stationary.has(rows[i])) {
            while (wanted[at] !== rows[i]) target[at++] = ++slot;
            target[at++] = slot + 1;
        }
        original[i] = ++slot;
        tree[slot] = 1;
    }
    while (at < wanted.length) target[at++] = ++slot;
    // Linear construction of the Fenwick tree from the initial occupancy.
    for (let i = 1; i <= slot; ++i) {
        const parent = i + (i & -i);
        if (parent <= slot) tree[parent] += tree[i];
    }
    function rank(index) {
        let sum = 0;
        for (let i = index - 1; i > 0; i -= i & -i) sum += tree[i];
        return sum;
    }
    function change(index, delta) {
        for (let i = index; i <= slot; i += i & -i) tree[i] += delta;
    }
    let length = rows.length;
    for (let i = wanted.length - 1; i >= 0; --i) {
        const key = wanted[i];
        if (stationary.has(key)) continue;
        const anchor = i + 1 === wanted.length ? length : rank(target[i + 1]);
        if (!positions.has(key)) {
            let first = i;
            while (first > 0 && !positions.has(wanted[first - 1])) --first;
            for (let j = i; j >= first; --j) {
                steps.push({op: "insert", index: anchor, key: wanted[j]});
                change(target[j], 1);
                ++length;
            }
            i = first;
        } else {
            const source = original[positions.get(key)];
            const from = rank(source);
            const to = anchor - (from < anchor ? 1 : 0);
            if (from !== to) steps.push({op: "move", from, to});
            change(source, -1);
            change(target[i], 1);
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
            // Reverse-ordered inserts at one index are one contiguous
            // range in the final model. Qt accepts an array of row objects
            // in insert(), issuing one rowsInserted notification.
            let last = at;
            while (last + 1 < steps.length && steps[last + 1].op === "insert"
                    && steps[last + 1].index === step.index) ++last;
            const inserted = [];
            for (let i = last; i >= at; --i) {
                const key = steps[i].key;
                const row = Object.assign({}, values ? values[key] : {});
                row[role] = key;
                inserted.push(row);
            }
            model.insert(step.index, inserted.length === 1 ? inserted[0] : inserted);
            at = last;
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

// Reconcile visible object identities without reusing keys for removed objects.
// Do not key by display name or app ID: both may be recycled by providers.
function identityRecords(previous, items, lastKey) {
    const byItem = new Map();
    for (const record of previous)
        if (record && record.item && !byItem.has(record.item))
            byItem.set(record.item, record);
    const seen = new Set(), records = [];
    let nextKey = lastKey;
    for (const item of items) {
        if (!item || seen.has(item)) continue;
        seen.add(item);
        records.push(byItem.get(item) || {key: String(++nextKey), item});
    }
    return {records, nextKey};
}
