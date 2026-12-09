"""Build a bounded, read-only tree from the observed same-user snapshot."""
from collections import defaultdict

from .processes import MAX_ROWS, filter_processes, select_processes


def tree_rows(rows, identities, query, order, limit=MAX_ROWS, *, collapsed=()):
    if not 1 <= limit <= MAX_ROWS:
        raise ValueError('invalid tree limit')
    # Index the snapshot once; an ambiguous PID must never become a parent
    # or a selectable row, even when it appears three or more times.
    by_pid = {}
    duplicates = set()
    for row in rows:
        pid = row['pid']
        if pid in by_pid:
            del by_pid[pid]
            duplicates.add(pid)
        elif pid not in duplicates:
            by_pid[pid] = row
    unique = by_pid.values()
    searching = bool(query.strip())
    matched = filter_processes(unique, query) if searching else unique
    if searching and not matched:
        return []
    matches = {r['pid'] for r in matched} if searching else by_pid
    # Rank hits before spending the display budget on ancestors. For sparse
    # searches, even two sorts touch at most half the original rows: the hits
    # and the bounded visible set. Broad searches retain the single full sort.
    sparse = searching and len(matched) + limit <= len(unique) // 2
    collapsed = set(collapsed) if not searching else set()
    # In large trees, collapsed subtrees and branches beyond the visible
    # budget do not need sort keys, even with every branch expanded.
    # Keep the full sort for search (hit priority needs a global rank);
    # all parent identities are still checked below.
    lazy = not searching and len(unique) > max(128, limit)
    if sparse:
        matching = select_processes(matched, '', order, limit)
    elif lazy:
        ranked = unique
    else:
        ranked = select_processes(unique, '', order, len(unique))
        matching = [r for r in ranked if r['pid'] in matches] if searching else ranked

    # Only the selected hits and their ancestors can appear in a search.
    # Walk the complete ancestor chains (even beyond the display budget) so
    # inconsistent cycles are broken at the same smallest PID as the full tree.
    parents = {}
    done = set()
    starts = (r['pid'] for r in matching[:limit]) if searching else by_pid
    for pid in starts:
        path, index = [], {}
        current = pid
        while current not in done:
            if current in index:
                parents.pop(min(path[index[current]:]))
                break
            index[current] = len(path)
            path.append(current)
            parent = by_pid[current].get('parentPid')
            if parent not in by_pid or parent == current:
                break
            child_id, parent_id = identities.get(current), identities.get(parent)
            if not (child_id and parent_id and child_id['uid'] == parent_id['uid']
                    and parent_id['startTicks'] <= child_id['startTicks']):
                break
            parents[current] = parent
            current = parent
        done.update(path)

    if searching:
        shown = {r['pid'] for r in matching[:limit]}
        for row in matching[:limit]:
            current = parents.get(row['pid'])
            while current is not None and len(shown) < limit:
                if current in shown:
                    break
                shown.add(current)
                current = parents.get(current)
    else:
        shown = by_pid

    if sparse:
        ranked = select_processes((by_pid[pid] for pid in shown), '', order, len(shown))
    children = defaultdict(list)
    # Ranking determines sibling order, never overrides ancestry.
    for row in ranked:
        pid = row['pid']
        if pid in shown:
            parent = parents.get(pid)
            children[parent if parent in shown else None].append(pid)

    def ordered_branch(branch, budget):
        if not lazy or len(branch) <= 1:
            return branch
        return [row['pid'] for row in select_processes(
            (by_pid[pid] for pid in branch), '', order, budget)]

    output = []
    stack = [(pid, 0) for pid in reversed(ordered_branch(children[None], limit))]
    while stack and len(output) < limit:
        pid, depth = stack.pop()
        branch = children.get(pid, ())
        is_collapsed = pid in collapsed
        output.append(dict(by_pid[pid], treeDepth=depth,
                           treeChildren=len(branch), contextOnly=pid not in matches,
                           treeCollapsed=is_collapsed and bool(branch)))
        if branch and not is_collapsed and len(output) < limit:
            ordered = ordered_branch(branch, limit - len(output))
            stack.extend((child, depth+1) for child in reversed(ordered))
    return output


def identity_key(identity):
    if not identity:
        return None
    fields = ('pid', 'uid', 'startTicks', 'device', 'inode', 'name')
    if any(key not in identity for key in fields):
        return None
    return tuple(identity[key] for key in fields)


def current_collapses(saved, identities):
    # No collapsed branches is the default, including in flat-list mode.
    # Otherwise only the previously collapsed PIDs can survive this refresh.
    if not saved:
        return set()
    return {key for key in saved if identity_key(identities.get(key[0])) == key}
