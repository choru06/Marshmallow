"""Invalidate cached write approvals without discarding tab navigation."""


def invalidate_operation_snapshots(tabs):
    # New tabs can share a snapshot. Preserve read-only rows and replace the
    # mapping instead of mutating it or retaining stale write identities.
    for tab in tabs:
        tab.replace_snapshot(dict(tab.snapshot, directoryIdentity=None, mutationIdentities={}))
