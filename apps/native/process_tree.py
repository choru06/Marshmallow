"""Build a bounded, read-only tree from the observed same-user snapshot."""
from collections import Counter, defaultdict

from .processes import MAX_ROWS, filter_processes, select_processes


def tree_rows(rows, identities, query, order, limit=MAX_ROWS, *, collapsed=()):
    if not 1 <= limit <= MAX_ROWS:
        raise ValueError('invalid tree limit')
    counts = Counter(r['pid'] for r in rows)
    unique = [r for r in rows if counts[r['pid']] == 1]
    searching = bool(query.strip())
    matched = filter_processes(unique, query) if searching else unique
    if searching and not matched:
        return []
    by_pid = {r['pid']: r for r in unique}
    matches = {r['pid'] for r in matched} if searching else by_pid
    # Rank hits before spending the display budget on ancestors. For sparse
    # searches, even two sorts touch at most half the original rows: the hits
    # and the bounded visible set. Broad searches retain the single full sort.
    sparse = searching and len(matched) + limit <= len(unique) // 2
    if sparse:
        matching = select_processes(matched, '', order, limit)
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
            child_id, parent_id = identities.get(current), identities.get(parent)
            if not (parent in by_pid and parent != current and child_id and parent_id
                    and child_id['uid'] == parent_id['uid']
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
        shown = set(by_pid)

    if sparse:
        ranked = select_processes((by_pid[pid] for pid in shown), '', order, len(shown))
    children = defaultdict(list)
    # Ranking determines sibling order, never overrides ancestry.
    for row in ranked:
        pid = row['pid']
        if pid in shown:
            parent = parents.get(pid)
            children[parent if parent in shown else None].append(pid)

    collapsed = set(collapsed) if not searching else set()
    output = []
    stack = [(pid, 0) for pid in reversed(children[None])]
    while stack and len(output) < limit:
        pid, depth = stack.pop()
        output.append(dict(by_pid[pid], treeDepth=depth,
                           treeChildren=len(children[pid]), contextOnly=pid not in matches,
                           treeCollapsed=pid in collapsed and bool(children[pid])))
        if pid not in collapsed:
            stack.extend((child, depth+1) for child in reversed(children[pid]))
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
