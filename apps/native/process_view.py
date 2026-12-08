"""Build public process rows without materializing unrelated selections."""
import os

from .process_stop import eligible, supported


def _projector(identities, generation):
    uid = os.getuid()
    if uid != os.geteuid():
        uid = -1
    token = str(generation)
    can_stop = supported()
    own_pid = {os.getpid()}

    def project(row):
        identity = identities.get(row['pid'])
        actionable = identity is not None and not row.get('contextOnly', False)
        return dict(row, selectionToken=token,
                    gpuDetailAllowed=actionable and uid > 0 and identity['uid'] == uid,
                    stopAllowed=actionable and can_stop and eligible(identity, uid, own_pid))

    return project


def project_rows(rows, identities, generation):
    project = _projector(identities, generation)
    return [project(row) for row in rows]


def project_selection(rows, identities, generation, pid):
    # Context-only ancestors cannot be selected. Select from the same bounded
    # view as the list, then project only the one row the user requested.
    for row in rows:
        if row['pid'] == pid and not row.get('contextOnly', False):
            return _projector(identities, generation)(row)
    return {}
