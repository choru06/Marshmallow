"""Build a bounded, read-only tree from the observed same-user snapshot."""
from collections import Counter, defaultdict

from .processes import MAX_ROWS, filter_processes, select_processes, _order_key


def tree_rows(rows, identities, query, order, limit=MAX_ROWS, *, collapsed=()):
    if not 1 <= limit <= MAX_ROWS:
        raise ValueError('invalid tree limit')
    counts = Counter(r['pid'] for r in rows)
    unique = [r for r in rows if counts[r['pid']] == 1]
    searching = bool(query.strip())
    if searching:
        hits = filter_processes(unique, query)
        if not hits:
            return []
        matches = {r['pid'] for r in hits}
    by_pid = {r['pid']: r for r in unique}
    # Rank matching rows first so a deep ancestor chain cannot crowd the
    # actual search hit out of the bounded display. Spare space shows context.
    if searching:
        matching = select_processes(hits, '', order, limit)
    else:
        ranked = select_processes(unique, '', order, len(unique))
        matches = by_pid

    # Only the selected hits and their ancestors can appear in a search.
    # Walk the complete ancestor chains (even beyond the display budget) so
    # inconsistent cycles are broken at the same smallest PID as the full tree.
    parents = {}
    done = set()
    starts = (r['pid'] for r in matching) if searching else by_pid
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
        shown = {r['pid'] for r in matching}
        for row in matching:
            current = parents.get(row['pid'])
            while current is not None and len(shown) < limit:
                if current in shown:
                    break
                shown.add(current)
                current = parents.get(current)
        # Only displayed hits and their context need sibling ranking. A full
        # hit budget needs no second sort; context may precede a hit by rank.
        ranked = (matching if len(shown) == len(matching) else
                  sorted((by_pid[pid] for pid in shown), key=_order_key(order)))
    else:
        shown = set(by_pid)

    children = defaultdict(list)
    # Global ranking determines sibling order, never overrides ancestry.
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
    if not saved:
        return set()
    return {key for row in identities.values() if (key := identity_key(row)) in saved}
